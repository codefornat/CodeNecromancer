"""Resurrection Workshop workspace support.

Locking (task 2.14) plus storage, confinement and cleanup (task 2.7). Every
mutation of a workspace runs inside ``workspace_mutation``.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import threading
import time
from pathlib import Path
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException

from app import sessions, storage
from app.config import settings

logger = logging.getLogger(__name__)


# --- Locking ---

_POLL_SECONDS = 0.02

_registry_guard = threading.Lock()
_registry: dict[str, threading.Lock] = {}

_clock: Callable[[], float] = time.time


def set_clock(clock: Callable[[], float] | None) -> None:
    """Replace the wall clock used for lease timestamps (tests). None restores time.time."""
    global _clock
    _clock = clock or time.time


@dataclass(frozen=True)
class LeaseHandle:
    workspace_id: str
    epoch: int
    owner: str
    # Set by the heartbeat thread when the stored epoch no longer matches (lease taken over).
    lost: threading.Event = field(default_factory=threading.Event, compare=False, repr=False)


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _iso(ts: float) -> str:
    # Fixed-width UTC format, so string order equals time order.
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _process_lock(workspace_id: str) -> threading.Lock:
    with _registry_guard:
        lock = _registry.get(workspace_id)
        if lock is None:
            lock = _registry[workspace_id] = threading.Lock()
        return lock


def reconcile_hook(workspace_id: str) -> None:
    """Called on takeover of an expired lease, while the new holder owns the lease.

    Runs the journal reconciliation before the new holder proceeds. The caller holds the lease,
    so this is inside the workspace lock.
    """
    _reconcile_locked(workspace_id)


def _try_acquire(workspace_id: str, owner: str) -> LeaseHandle | None:
    """One compare-and-set attempt. Returns None when a live lease is held."""
    now = _clock()
    conn = storage._connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT lease_epoch, expires_at FROM workspace_locks WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchone()
            if row is not None and row["expires_at"] > _iso(now):
                conn.rollback()
                return None
            if conn.execute(
                "UPDATE workspaces SET lease_epoch = lease_epoch + 1 WHERE id = ?", (workspace_id,)
            ).rowcount == 0:
                conn.rollback()
                raise _error(404, "workspace_not_found", "Workspace not found.")
            epoch = conn.execute(
                "SELECT lease_epoch FROM workspaces WHERE id = ?", (workspace_id,)
            ).fetchone()["lease_epoch"]
            # The row is written with a fresh expiry in the same transaction, so no other
            # acquirer can take the lease while a takeover is being reconciled.
            conn.execute(
                """INSERT INTO workspace_locks
                   (workspace_id, holder_token, lease_epoch, acquired_at, heartbeat_at, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(workspace_id) DO UPDATE SET holder_token = excluded.holder_token,
                   lease_epoch = excluded.lease_epoch, acquired_at = excluded.acquired_at,
                   heartbeat_at = excluded.heartbeat_at, expires_at = excluded.expires_at""",
                (
                    workspace_id,
                    owner,
                    epoch,
                    _iso(now),
                    _iso(now),
                    _iso(now + settings.lease_timeout_seconds),
                ),
            )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    finally:
        conn.close()
    handle = LeaseHandle(workspace_id, epoch, owner)
    if row is not None:  # takeover of an expired lease
        try:
            reconcile_hook(workspace_id)
        except BaseException:
            release_lease(handle)
            raise
    return handle


def acquire_lease(workspace_id: str, owner: str, wait_seconds: float = 5) -> LeaseHandle:
    """Acquire the DB lease, or raise 409 workspace_busy after wait_seconds."""
    deadline = time.monotonic() + wait_seconds
    while True:
        handle = _try_acquire(workspace_id, owner)
        if handle is not None:
            return handle
        if time.monotonic() >= deadline:
            raise _error(409, "workspace_busy", "Workspace is busy with another operation.")
        time.sleep(_POLL_SECONDS)


def release_lease(handle: LeaseHandle) -> bool:
    """Delete the lease row only if the stored epoch still equals the handle's."""
    conn = storage._connect()
    try:
        with conn:
            deleted = conn.execute(
                "DELETE FROM workspace_locks WHERE workspace_id = ? AND lease_epoch = ?",
                (handle.workspace_id, handle.epoch),
            ).rowcount
    finally:
        conn.close()
    return bool(deleted)


def check_epoch(handle: LeaseHandle) -> None:
    """Raise 409 lease_lost unless the handle still owns the current lease."""
    conn = storage._connect()
    try:
        row = conn.execute(
            "SELECT lease_epoch, holder_token FROM workspace_locks WHERE workspace_id = ?",
            (handle.workspace_id,),
        ).fetchone()
    finally:
        conn.close()
    if handle.lost.is_set() or row is None or row["lease_epoch"] != handle.epoch:
        raise _lease_lost()


def _lease_lost() -> HTTPException:
    return _error(409, "lease_lost", "The workspace lease was lost; the operation was aborted.")


def _heartbeat_interval() -> float:
    """Renewal period: a quarter of the lease timeout (15 s for the default 60 s lease)."""
    return settings.lease_timeout_seconds / 4


def _renew(handle: LeaseHandle) -> bool:
    """Extend expires_at if the handle still owns the lease. False when the stored epoch changed."""
    now = _clock()
    conn = storage._connect()
    try:
        with conn:
            return bool(conn.execute(
                "UPDATE workspace_locks SET heartbeat_at = ?, expires_at = ? "
                "WHERE workspace_id = ? AND lease_epoch = ? AND holder_token = ?",
                (_iso(now), _iso(now + settings.lease_timeout_seconds),
                 handle.workspace_id, handle.epoch, handle.owner),
            ).rowcount)
    finally:
        conn.close()


class _Heartbeat:
    """Daemon thread renewing a lease every ``_heartbeat_interval()``; sets ``handle.lost`` on loss."""

    def __init__(self, handle: LeaseHandle) -> None:
        self._handle = handle
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"lease-heartbeat-{handle.epoch}", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(max(_heartbeat_interval(), 0.01)):
            try:
                if not _renew(self._handle):
                    self._handle.lost.set()
                    return
            except Exception:
                logger.exception("lease heartbeat failed workspace=%s", self._handle.workspace_id)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not threading.current_thread():
            self._thread.join(timeout=5)


@contextmanager
def workspace_mutation(
    workspace_id: str, owner: str | None = None, wait_seconds: float = 5, reconcile: bool = True
) -> Iterator[LeaseHandle]:
    """Hold the in-process lock and the DB lease for the whole body; release both on every exit.

    A heartbeat keeps the lease alive while the body runs. Pending journal rows are reconciled
    after the lease is held and before the body starts (``reconcile=False`` only for deletion).
    """
    owner = owner or str(uuid4())
    lock = _process_lock(workspace_id)
    if not lock.acquire(timeout=wait_seconds):
        raise _error(409, "workspace_busy", "Workspace is busy with another operation.")
    try:
        handle = acquire_lease(workspace_id, owner, wait_seconds)
        heartbeat = _Heartbeat(handle)
        try:
            if reconcile:
                _reconcile_locked(workspace_id)
            yield handle
        finally:
            heartbeat.stop()
            release_lease(handle)
    finally:
        lock.release()


# --- Storage ---
#
# Layout: <workspace_dir>/<workspace_id>/{original,working,.journal}. ``original/`` is written
# once at creation and never again. User bytes are only read and written, never executed.

_FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_RETRIES = 3
_RETRY_SLEEP = 0.05
_CLEANUP_LOCK_WAIT = 0.2


class WorkspacePathError(HTTPException):
    """Unsafe or unknown workspace path. 400 invalid_path, or 404 for an unknown workspace id."""

    def __init__(self, status: int = 400, code: str = "invalid_path", message: str = "Invalid path.") -> None:
        super().__init__(status_code=status, detail={"code": code, "message": message})


def _invalid(message: str = "Invalid path.") -> WorkspacePathError:
    return WorkspacePathError(400, "invalid_path", message)


def _valid_id(workspace_id: str) -> str:
    """Canonical lowercase UUID string, or 404 workspace_not_found."""
    try:
        parsed = UUID(str(workspace_id))
    except (ValueError, AttributeError, TypeError):
        raise WorkspacePathError(404, "workspace_not_found", "Workspace not found.") from None
    if str(parsed) != str(workspace_id).lower():
        raise WorkspacePathError(404, "workspace_not_found", "Workspace not found.")
    return str(parsed)


def _is_link(path: os.PathLike | str) -> bool:
    """True for symlinks and Windows reparse points (junctions, mount points). False if missing."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT)


def _workspace_root(workspace_id: str) -> Path:
    return Path(settings.workspace_dir).resolve() / _valid_id(workspace_id)


def _split_relpath(relative_path: str) -> list[str]:
    """Validate a relative path purely lexically and return its components."""
    if not isinstance(relative_path, str) or not relative_path:
        raise _invalid()
    if len(relative_path) > settings.max_path_length:
        raise _invalid()
    if "\\" in relative_path or "\x00" in relative_path or ":" in relative_path:
        raise _invalid()  # backslash (also UNC and \\?\), NUL, drive letter or ADS colon
    if relative_path.startswith("/"):
        raise _invalid()
    parts = relative_path.split("/")
    for part in parts:
        if part in ("", ".", "..") or part != part.rstrip(". ") or any(ord(c) < 32 for c in part):
            raise _invalid()
    return parts


def _checked_working_root(workspace_id: str) -> Path:
    """``working/`` after verifying the workspace root and ``working/`` are real directories."""
    root = _workspace_root(workspace_id)
    working = root / "working"
    for directory in (root, working):
        if _is_link(directory):
            raise _invalid()
    if not working.is_dir():
        raise WorkspacePathError(404, "workspace_not_found", "Workspace not found.")
    return working


def resolve_path(workspace_id: str, relative_path: str) -> Path:
    """Absolute path under ``working/`` for ``relative_path``, or raise WorkspacePathError.

    Rejects symlinks and reparse points on every existing component.
    """
    parts = _split_relpath(relative_path)
    working = _checked_working_root(workspace_id)
    current = working
    for part in parts:
        current = current / part
        try:
            os.lstat(current)
        except FileNotFoundError:
            break
        except (OSError, ValueError):  # e.g. WinError 123 for '<' or '*' in a name
            raise _invalid() from None
        if _is_link(current):
            raise _invalid()
    candidate = working.joinpath(*parts)
    try:
        resolved = os.path.normcase(os.path.realpath(candidate))
        base = os.path.normcase(os.path.realpath(working))
    except (OSError, ValueError):
        raise _invalid() from None
    if not resolved.startswith(base + os.sep):
        raise _invalid()
    return candidate


def read_working_file(workspace_id: str, relative_path: str) -> bytes:
    path = resolve_path(workspace_id, relative_path)
    if not path.is_file():
        raise WorkspacePathError(404, "file_not_found", "File not found.")
    return path.read_bytes()


def list_working_files(workspace_id: str) -> list[str]:
    """Sorted POSIX relative paths of all files in ``working/``. Raises on any link or reparse point."""
    working = _checked_working_root(workspace_id)
    found: list[str] = []
    stack: list[tuple[Path, str]] = [(working, "")]
    while stack:
        directory, prefix = stack.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                if _is_link(entry.path):
                    raise _invalid()
                rel = prefix + entry.name
                if entry.is_dir(follow_symlinks=False):
                    stack.append((Path(entry.path), rel + "/"))
                elif entry.is_file(follow_symlinks=False):
                    found.append(rel)
    return sorted(found)


def get_workspace(project_id: str) -> dict | None:
    """The workspace row for a project, or None when the project has no stored source."""
    conn = storage._connect()
    try:
        row = conn.execute(
            "SELECT * FROM workspaces WHERE project_id = ? ORDER BY created_at DESC LIMIT 1", (project_id,)
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row is not None else None


def project_id_of(workspace_id: str) -> str | None:
    """The owning project's id for a workspace, or None when the workspace does not exist."""
    conn = storage._connect()
    try:
        row = conn.execute("SELECT project_id FROM workspaces WHERE id = ?", (str(workspace_id),)).fetchone()
    finally:
        conn.close()
    return row["project_id"] if row else None


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest_hash(file_hashes: dict[str, str]) -> str:
    return _sha256(json.dumps(file_hashes, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _integrity_error() -> HTTPException:
    return _error(409, "source_integrity_error", "Stored source does not match the analysed snapshot.")


def _replace_with_retry(src: Path, dst: Path) -> None:
    for attempt in range(_RETRIES + 3):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == _RETRIES + 2:
                raise
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32) or attempt == _RETRIES + 2:
                raise
        time.sleep(_RETRY_SLEEP * (attempt + 1))


def atomic_write(handle: LeaseHandle, relative_path: str, data: bytes) -> str:
    """Replace a working file atomically and return its new SHA-256.

    Only callable with the handle yielded by ``workspace_mutation``; the lease epoch is
    re-checked immediately before the replace.
    """
    if not isinstance(handle, LeaseHandle):
        raise TypeError("atomic_write requires a LeaseHandle from workspace_mutation")
    target = resolve_path(handle.workspace_id, relative_path)
    if not target.parent.is_dir() or target.is_dir():
        raise WorkspacePathError(404, "file_not_found", "File not found.")
    temp = target.parent / f".tmp-{uuid4().hex}"
    try:
        with open(temp, "xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        check_epoch(handle)
        _replace_with_retry(temp, target)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass
    return _sha256(data)


def _remove_tree(path: Path) -> int:
    """Remove ``path`` without following links. Returns bytes of regular files removed."""
    if _is_link(path):
        _remove_leaf(path, is_dir_link=True)
        return 0
    freed = 0
    with os.scandir(path) as it:
        entries = list(it)
    for entry in entries:
        child = Path(entry.path)
        if _is_link(child):
            _remove_leaf(child, is_dir_link=True)
        elif entry.is_dir(follow_symlinks=False):
            freed += _remove_tree(child)
        else:
            try:
                freed += entry.stat(follow_symlinks=False).st_size
            except OSError:
                pass
            _remove_leaf(child, is_dir_link=False)
    _chmod_quiet(path, 0o700)
    os.rmdir(path)
    return freed


def _chmod_quiet(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _remove_leaf(path: Path, is_dir_link: bool) -> None:
    """Delete a file or a link itself (never its target), clearing read-only on failure."""
    def attempt() -> None:
        if is_dir_link and not os.path.islink(path) and os.path.isdir(path):
            os.rmdir(path)  # junction: removes the link only
        else:
            try:
                os.unlink(path)
            except (IsADirectoryError, PermissionError):
                if is_dir_link and os.path.isdir(path):
                    os.rmdir(path)
                else:
                    raise
    try:
        attempt()
    except PermissionError:
        _chmod_quiet(path, 0o666)
        attempt()


def _db_remove(workspace_id: str) -> None:
    conn = storage._connect()
    try:
        with conn:
            conn.execute("DELETE FROM ownership WHERE record_type = 'workspace' AND record_id = ?", (workspace_id,))
            conn.execute("DELETE FROM reservations WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))
    finally:
        conn.close()


def _set_status(workspace_id: str, status: str) -> None:
    conn = storage._connect()
    try:
        with conn:
            conn.execute("UPDATE workspaces SET status = ? WHERE id = ?", (status, workspace_id))
    finally:
        conn.close()


def _row_exists(workspace_id: str) -> bool:
    conn = storage._connect()
    try:
        return conn.execute("SELECT 1 FROM workspaces WHERE id = ?", (workspace_id,)).fetchone() is not None
    finally:
        conn.close()


def _remove_dir_with_retry(root: Path) -> int | None:
    """Bytes freed, or None after persistent PermissionError. Missing directory counts as done."""
    freed = 0
    for attempt in range(_RETRIES):
        try:
            if os.path.lexists(root):
                freed += _remove_tree(root)
            return freed
        except PermissionError:
            if attempt < _RETRIES - 1:
                time.sleep(_RETRY_SLEEP * (attempt + 1))
    return None


def _delete(workspace_id: str, wait_seconds: float) -> int | None:
    """Delete under the workspace lock for the whole deletion. Bytes freed, or None if deferred."""
    workspace_id = _valid_id(workspace_id)
    root = _workspace_root(workspace_id)
    if not _row_exists(workspace_id):
        return _remove_dir_with_retry(root)  # orphan directory without a DB row
    with workspace_mutation(workspace_id, wait_seconds=wait_seconds, reconcile=False):
        freed = _remove_dir_with_retry(root)
        if freed is None:
            _set_status(workspace_id, "pending_deletion")
            return None
        _db_remove(workspace_id)  # only after the directory is gone
        return freed


def delete_workspace(workspace_id: str, wait_seconds: float = 5) -> bool:
    """Delete a workspace's files and rows. False when deferred as ``pending_deletion``.

    Raises 409 workspace_busy if the lock cannot be taken within ``wait_seconds``.
    """
    return _delete(workspace_id, wait_seconds) is not None


def _iso_ms(ts: float) -> str:
    # Same format as the SQLite default timestamps (millisecond precision).
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(ts * 1000) % 1000:03d}Z"


def _is_expired(row, now: float) -> bool:
    ttl = settings.effective_workspace_ttl_seconds
    return row["status"] == "pending_deletion" or (
        ttl is not None and row["last_activity_at"] < _iso_ms(now - ttl)
    )


def run_cleanup_pass(now: float | None = None) -> dict[str, int]:
    """Delete expired and ``pending_deletion`` workspaces. Busy workspaces are skipped until next pass.

    Logs only the workspace id, outcome and byte count.
    """
    now = _clock() if now is None else now
    try:
        retry_pending_recovery()
    except Exception:
        logger.exception("workspace recovery retry failed")
    conn = storage._connect()
    try:
        rows = conn.execute("SELECT id, status, last_activity_at FROM workspaces").fetchall()
    finally:
        conn.close()
    result = {"deleted": 0, "busy": 0, "pending": 0, "bytes": 0}
    for row in rows:
        if not _is_expired(row, now):
            continue
        try:
            freed = _delete(row["id"], _CLEANUP_LOCK_WAIT)
        except HTTPException as exc:
            if getattr(exc, "detail", {}).get("code") != "workspace_busy":
                logger.warning("workspace cleanup id=%s outcome=error", row["id"])
                continue
            outcome, freed = "busy", 0
        except Exception:
            logger.exception("workspace cleanup id=%s outcome=error", row["id"])
            continue
        else:
            outcome = "pending" if freed is None else "deleted"
        result[outcome] += 1
        result["bytes"] += freed or 0
        logger.info("workspace cleanup id=%s outcome=%s bytes=%d", row["id"], outcome, freed or 0)
    return result


def ensure_not_expired(workspace_id: str, now: float | None = None) -> None:
    """Raise 404 workspace_not_found for an unknown or expired workspace, cleaning it up first."""
    now = _clock() if now is None else now
    conn = storage._connect()
    try:
        row = conn.execute(
            "SELECT id, status, last_activity_at FROM workspaces WHERE id = ?", (str(workspace_id),)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise _error(404, "workspace_not_found", "Workspace not found.")
    if _is_expired(row, now):
        try:
            _delete(row["id"], _CLEANUP_LOCK_WAIT)
        except HTTPException:
            pass  # busy; the next pass retries
        raise _error(404, "workspace_not_found", "Workspace not found.")


def create_workspace(project_id: str, session_hash: str, files: dict[str, bytes], snapshot: dict) -> str:
    """Store validated files under ``original/``, verify them against the snapshot, copy to ``working/``.

    Returns the new workspace id. On any failure partial directories and rows are removed and the
    upload reservation is released uncommitted.
    """
    expected = dict(snapshot.get("file_hashes") or {})
    total = sum(len(data) for data in files.values())
    reservation = sessions.reserve(session_hash, "upload", total, len(files))
    workspace_id = str(uuid4())
    root = _workspace_root(workspace_id)
    row_created = False
    committed = False
    try:
        original, working = root / "original", root / "working"
        for directory in (original, working, root / ".journal"):
            directory.mkdir(parents=True)
        for rel, data in files.items():
            parts = _split_relpath(rel)
            target = original.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with open(target, "xb") as fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
            except FileExistsError:
                raise _integrity_error() from None
        # Verify what is on disk (paths and hashes) before any working copy exists.
        stored: dict[str, str] = {}
        for path in sorted(p for p in original.rglob("*") if p.is_file()):
            stored[path.relative_to(original).as_posix()] = _sha256(path.read_bytes())
        if stored != expected:
            raise _integrity_error()
        for rel in stored:
            dst = working.joinpath(*rel.split("/"))
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original.joinpath(*rel.split("/")), dst)
        for rel in stored:  # best effort read-only marking
            _chmod_quiet(original.joinpath(*rel.split("/")), 0o444)
        ttl = settings.effective_workspace_ttl_seconds
        now = _clock()
        conn = storage._connect()
        try:
            with conn:
                conn.execute(
                    """INSERT INTO workspaces (id, project_id, owner_session_hash, original_sha256_manifest,
                       source_manifest_sha256, expires_at) VALUES (?, ?, ?, ?, ?, ?)""",
                    (workspace_id, project_id, session_hash, json.dumps(stored, sort_keys=True),
                     _manifest_hash(stored), _iso_ms(now + ttl) if ttl else None),
                )
                conn.execute(
                    "INSERT INTO ownership (record_type, record_id, owner_session_hash) VALUES ('workspace', ?, ?)",
                    (workspace_id, session_hash),
                )
            row_created = True
        finally:
            conn.close()
        sessions.release(reservation.id, True, workspace_id=workspace_id)
        committed = True
        return workspace_id
    finally:
        if not committed:
            try:
                sessions.release(reservation.id, False)
            finally:
                if row_created:
                    _db_remove(workspace_id)
                if os.path.lexists(root):
                    _remove_dir_with_retry(root)


# --- Backups, operation journal and apply_seq (task 4.2) ---
#
# Journal states: pending -> file_replaced -> committed | aborted. ``commit_journal`` changes the
# repair row, assigns ``apply_seq`` and marks the journal row committed in ONE BEGIN IMMEDIATE
# transaction that first re-checks the lease epoch (fencing).

JOURNAL_ROW_BYTES = 2048  # quota reserved for one journal row
_OPEN_STATES = ("pending", "file_replaced")
_BACKUP_REF = re.compile(r"^\.journal/backups/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.bak$")
_STATUS_BY_OP = {"apply": ("proposed", "accepted"), "rollback": ("accepted", "rolled_back")}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@contextmanager
def _immediate() -> Iterator[sqlite3.Connection]:
    """Own connection in one ``BEGIN IMMEDIATE`` transaction: commit on success, rollback on error."""
    conn = storage._connect()
    try:
        conn.execute("PRAGMA busy_timeout = 15000")
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()


def _epoch_ok_in_tx(conn: sqlite3.Connection, handle: LeaseHandle) -> None:
    row = conn.execute(
        "SELECT lease_epoch, holder_token FROM workspace_locks WHERE workspace_id = ?", (handle.workspace_id,)
    ).fetchone()
    if handle.lost.is_set() or row is None or row["lease_epoch"] != handle.epoch:
        raise _lease_lost()


def next_apply_seq(workspace_id: str) -> int:
    """The apply_seq the next commit will receive (not consumed; consumption happens in the commit tx)."""
    conn = storage._connect()
    try:
        row = conn.execute("SELECT next_apply_seq FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise _error(404, "workspace_not_found", "Workspace not found.")
    return int(row["next_apply_seq"])


def _consume_apply_seq(conn: sqlite3.Connection, workspace_id: str) -> int:
    row = conn.execute("SELECT next_apply_seq FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
    if row is None:
        raise _error(404, "workspace_not_found", "Workspace not found.")
    conn.execute("UPDATE workspaces SET next_apply_seq = next_apply_seq + 1 WHERE id = ?", (workspace_id,))
    return int(row["next_apply_seq"])


def _backup_path(workspace_id: str, operation_id: str, create: bool = False) -> Path:
    op = str(UUID(operation_id))
    journal = _workspace_root(workspace_id) / ".journal"
    backups = journal / "backups"
    if _is_link(journal) or _is_link(backups):
        raise _invalid()
    if create:
        backups.mkdir(parents=True, exist_ok=True)
    return backups / f"{op}.bak"


def write_backup(handle: LeaseHandle, operation_id: str, prior_bytes: bytes) -> tuple[str, str]:
    """Write the exact prior bytes to ``.journal/backups/<operation_id>.bak``, fsync, verify the hash.

    Returns ``(backup_ref, sha256)``. The lease epoch is checked before anything is written.
    """
    check_epoch(handle)
    path = _backup_path(handle.workspace_id, operation_id, create=True)
    expected = _sha256(prior_bytes)
    try:
        with open(path, "xb") as fh:
            fh.write(prior_bytes)
            fh.flush()
            os.fsync(fh.fileno())
        if _sha256(path.read_bytes()) != expected:
            raise _error(500, "backup_failed", "The backup could not be verified.")
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise
    return f".journal/backups/{path.name}", expected


def read_backup(workspace_id: str, backup_ref: str, expected_sha256: str) -> bytes:
    """Exact backup bytes, verified against ``expected_sha256``; 409 backup_corrupt otherwise."""
    if not isinstance(backup_ref, str) or not _BACKUP_REF.match(backup_ref):
        raise _error(409, "backup_corrupt", "The backup is missing or does not match its recorded hash.")
    try:
        path = _backup_path(workspace_id, backup_ref.rsplit("/", 1)[1][:-4])
        data = path.read_bytes()
    except (OSError, WorkspacePathError):
        raise _error(409, "backup_corrupt", "The backup is missing or does not match its recorded hash.") from None
    if _sha256(data) != expected_sha256:
        raise _error(409, "backup_corrupt", "The backup is missing or does not match its recorded hash.")
    return data


def delete_backup(workspace_id: str, operation_id: str) -> None:
    """Best-effort removal of a backup whose operation never reached the journal."""
    try:
        os.unlink(_backup_path(workspace_id, operation_id))
    except (OSError, WorkspacePathError, ValueError):
        pass


def begin_journal(
    handle: LeaseHandle, op_type: str, repair_ids: list[str], file: str, pre_sha256: str, post_sha256: str,
    backup_ref: str, backup_sha256: str, operation_id: str | None = None,
) -> str:
    """Record intent (state ``pending``, backup already durable). Returns the journal id."""
    if op_type not in _STATUS_BY_OP:
        raise ValueError(f"unknown op_type {op_type!r}")
    check_epoch(handle)
    status_from, status_to = _STATUS_BY_OP[op_type]
    journal_id = operation_id or str(uuid4())
    seq = next_apply_seq(handle.workspace_id) if op_type == "apply" else None
    with _immediate() as conn:
        conn.execute(
            """INSERT INTO operation_journal (id, workspace_id, repair_ids, op_type, file, prior_sha256, new_sha256,
               backup_ref, backup_sha256, status_from, status_to, apply_seq, lease_owner, lease_epoch, state, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
            (journal_id, handle.workspace_id, json.dumps(list(repair_ids)), op_type, file, pre_sha256, post_sha256,
             backup_ref, backup_sha256, status_from, status_to, seq, handle.owner, handle.epoch, _utc_now()),
        )
    return journal_id


def mark_file_replaced(journal_id: str) -> None:
    """pending -> file_replaced. A row already finished by a reconciler is left untouched."""
    conn = storage._connect()
    try:
        with conn:
            conn.execute(
                "UPDATE operation_journal SET state = 'file_replaced', updated_at = ? WHERE id = ? AND state = 'pending'",
                (_utc_now(), journal_id),
            )
    finally:
        conn.close()


def abort_journal(journal_id: str, needs_attention: bool = False) -> None:
    """Move an open journal row to ``aborted`` (the file was never replaced)."""
    conn = storage._connect()
    try:
        with conn:
            conn.execute(
                "UPDATE operation_journal SET state = 'aborted', needs_attention = ?, updated_at = ? "
                "WHERE id = ? AND state IN ('pending', 'file_replaced')",
                (int(needs_attention), _utc_now(), journal_id),
            )
    finally:
        conn.close()


def _finalize(conn: sqlite3.Connection, j: sqlite3.Row) -> int | None:
    """Change the repair rows to ``status_to`` and mark the journal row committed. Caller owns the tx."""
    now = _utc_now()
    seq = _consume_apply_seq(conn, j["workspace_id"]) if j["op_type"] == "apply" else None
    for repair_id in json.loads(j["repair_ids"]):
        if j["op_type"] == "apply":
            changed = conn.execute(
                "UPDATE repairs SET status = ?, apply_seq = ?, post_sha256 = ?, backup_ref = ?, backup_sha256 = ?, "
                "decided_at = ? WHERE id = ? AND workspace_id = ? AND status = ?",
                (j["status_to"], seq, j["new_sha256"], j["backup_ref"], j["backup_sha256"], now, repair_id,
                 j["workspace_id"], j["status_from"]),
            ).rowcount
        else:
            changed = conn.execute(
                "UPDATE repairs SET status = ?, decided_at = ? WHERE id = ? AND workspace_id = ? AND status = ?",
                (j["status_to"], now, repair_id, j["workspace_id"], j["status_from"]),
            ).rowcount
        if not changed:
            raise _error(409, "invalid_state", "The repair is no longer in the expected state.")
    conn.execute(
        "UPDATE operation_journal SET state = 'committed', apply_seq = COALESCE(?, apply_seq), committed_at = ?, "
        "updated_at = ? WHERE id = ?",
        (seq, now, now, j["id"]),
    )
    return seq


def commit_journal(journal_id: str, lease: LeaseHandle, bytes_adjust: int = 0) -> int | None:
    """Single DB transaction: verify the epoch, change the repair status, assign ``apply_seq`` (apply),
    mark the journal row committed. ``bytes_adjust`` (<= 0) lowers ``bytes_used`` for a shrinking file.

    Raises 409 lease_lost (nothing is changed) when the lease is no longer held. Returns apply_seq or None.
    """
    with _immediate() as conn:
        _epoch_ok_in_tx(conn, lease)
        j = conn.execute("SELECT * FROM operation_journal WHERE id = ?", (journal_id,)).fetchone()
        if j is None or j["workspace_id"] != lease.workspace_id or j["state"] not in _OPEN_STATES:
            raise _error(409, "journal_closed", "The operation is no longer open.")
        seq = _finalize(conn, j)
        if bytes_adjust:
            conn.execute(
                "UPDATE workspaces SET bytes_used = MAX(0, bytes_used + ?) WHERE id = ?",
                (bytes_adjust, lease.workspace_id),
            )
    return seq


# --- Degraded workspaces and reconciliation (task 4.3) ---

_retry_guard = threading.Lock()
_retry_pending: set[str] = set()


def is_degraded(workspace_id: str) -> bool:
    conn = storage._connect()
    try:
        row = conn.execute("SELECT degraded FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
    finally:
        conn.close()
    return bool(row and row["degraded"])


def require_not_degraded(workspace_id: str) -> None:
    """409 workspace_degraded for mutating calls on a quarantined workspace."""
    if is_degraded(workspace_id):
        raise _error(409, "workspace_degraded", "This workspace needs attention; changes are blocked until it is reviewed.")


def _file_hash(workspace_id: str, relative_path: str) -> str | None:
    """SHA-256 of the working file, or None when missing or unsafe."""
    try:
        path = resolve_path(workspace_id, relative_path)
        return _sha256(path.read_bytes()) if path.is_file() else None
    except (HTTPException, OSError):
        return None


def _remove_temp_files(workspace_id: str, relative_path: str) -> None:
    try:
        parent = resolve_path(workspace_id, relative_path).parent
        for temp in parent.glob(".tmp-*"):
            try:
                os.unlink(temp)
            except OSError:
                pass
    except (HTTPException, OSError):
        pass


def _repair_status(conn: sqlite3.Connection, j: sqlite3.Row) -> str | None:
    ids = json.loads(j["repair_ids"])
    row = conn.execute("SELECT status FROM repairs WHERE id = ? AND workspace_id = ?",
                       (ids[0] if ids else "", j["workspace_id"])).fetchone() if ids else None
    return row["status"] if row else None


def _quarantine(conn: sqlite3.Connection, j: sqlite3.Row) -> None:
    conn.execute("UPDATE operation_journal SET needs_attention = 1, updated_at = ? WHERE id = ?", (_utc_now(), j["id"]))
    conn.execute("UPDATE workspaces SET degraded = 1 WHERE id = ?", (j["workspace_id"],))
    logger.error("workspace quarantined id=%s journal=%s", j["workspace_id"], j["id"])


def _abort_entry(conn: sqlite3.Connection, j: sqlite3.Row, status: str | None) -> None:
    if status == j["status_to"]:  # the DB claims the change but the file is old: restore consistency
        if j["op_type"] == "apply":
            conn.execute(
                "UPDATE repairs SET status = ?, apply_seq = NULL, post_sha256 = NULL, backup_ref = NULL, "
                "backup_sha256 = NULL, decided_at = NULL WHERE id = ? AND workspace_id = ?",
                (j["status_from"], json.loads(j["repair_ids"])[0], j["workspace_id"]),
            )
        else:
            conn.execute("UPDATE repairs SET status = ? WHERE id = ? AND workspace_id = ?",
                         (j["status_from"], json.loads(j["repair_ids"])[0], j["workspace_id"]))
    attention = j["state"] == "file_replaced" or status != j["status_from"]
    conn.execute(
        "UPDATE operation_journal SET state = 'aborted', needs_attention = ?, updated_at = ? WHERE id = ?",
        (int(attention), _utc_now(), j["id"]),
    )


def _reconcile_entry(journal_id: str, current_hash: str | None) -> bool:
    """Apply the decision table to one open row. True when the row was aborted (temp files to clean)."""
    with _immediate() as conn:
        j = conn.execute("SELECT * FROM operation_journal WHERE id = ?", (journal_id,)).fetchone()
        if j is None or j["state"] not in _OPEN_STATES or j["needs_attention"]:
            return False
        status = _repair_status(conn, j)
        if current_hash is not None and current_hash == j["new_sha256"]:
            if status == j["status_from"]:
                _finalize(conn, j)  # roll forward
            elif status == j["status_to"]:
                now = _utc_now()
                conn.execute("UPDATE operation_journal SET state = 'committed', committed_at = ?, updated_at = ? "
                             "WHERE id = ?", (now, now, j["id"]))
            else:
                _quarantine(conn, j)
            return False
        if current_hash is not None and current_hash == j["prior_sha256"]:
            _abort_entry(conn, j, status)
            return True
        _quarantine(conn, j)  # neither pre nor post: never touch the file
        return False


def _reconcile_locked(workspace_id: str) -> None:
    """Reconcile every open journal row. The caller MUST hold the workspace lock and lease."""
    conn = storage._connect()
    try:
        rows = conn.execute(
            "SELECT id, file FROM operation_journal WHERE workspace_id = ? AND state IN ('pending', 'file_replaced') "
            "AND needs_attention = 0 ORDER BY started_at, rowid", (workspace_id,),
        ).fetchall()
    finally:
        conn.close()
    for row in rows:
        aborted = _reconcile_entry(row["id"], _file_hash(workspace_id, row["file"]))
        if aborted:
            _remove_temp_files(workspace_id, row["file"])


def reconcile_workspace(workspace_id: str, wait_seconds: float = 5) -> None:
    """Idempotent reconciliation under the workspace lock for its whole duration.

    Raises 409 workspace_busy when another holder has the lock; it never runs concurrently with one.
    Must not be called from inside ``workspace_mutation`` for the same workspace (the lock is not
    re-entrant); mutating operations reconcile automatically when they acquire the lease.
    """
    with workspace_mutation(_valid_id(workspace_id), wait_seconds=wait_seconds, reconcile=False):
        _reconcile_locked(workspace_id)


def recover_interrupted_operations(wait_seconds: float = 0.0) -> dict[str, list[str]]:
    """Reconcile every workspace with an open journal row (lifespan, before the first request).

    A workspace whose lock cannot be taken is skipped and remembered for retry
    (``retry_pending_recovery``). A workspace that ends up degraded is reported under
    ``degraded`` and never as recovered.
    """
    conn = storage._connect()
    try:
        ids = [r["workspace_id"] for r in conn.execute(
            "SELECT DISTINCT workspace_id FROM operation_journal WHERE state IN ('pending', 'file_replaced') "
            "AND needs_attention = 0 ORDER BY workspace_id").fetchall()]
    finally:
        conn.close()
    result: dict[str, list[str]] = {"recovered": [], "skipped_busy": [], "degraded": [], "failed": []}
    for workspace_id in ids:
        try:
            reconcile_workspace(workspace_id, wait_seconds)
        except HTTPException as exc:
            code = getattr(exc, "detail", {}).get("code") if isinstance(exc.detail, dict) else None
            if code == "workspace_busy":
                result["skipped_busy"].append(workspace_id)
                with _retry_guard:
                    _retry_pending.add(workspace_id)
            else:
                result["failed"].append(workspace_id)
            continue
        except Exception:
            logger.exception("workspace recovery failed id=%s", workspace_id)
            result["failed"].append(workspace_id)
            continue
        (result["degraded"] if is_degraded(workspace_id) else result["recovered"]).append(workspace_id)
    logger.info("workspace recovery %s", {k: len(v) for k, v in result.items()})
    return result


def retry_pending_recovery() -> None:
    """Retry workspaces a previous recovery pass skipped because their lock was busy."""
    with _retry_guard:
        pending = sorted(_retry_pending)
        _retry_pending.clear()
    for workspace_id in pending:
        try:
            reconcile_workspace(workspace_id, 0.0)
        except HTTPException:
            with _retry_guard:
                _retry_pending.add(workspace_id)
        except Exception:
            logger.exception("workspace recovery retry failed id=%s", workspace_id)
