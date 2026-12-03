"""Property 2: path confinement of ``workspace.resolve_path``."""

import hashlib
import os
import subprocess
from pathlib import Path

import pytest
from hypothesis import given, settings as hsettings, strategies as st

from app import storage, workspace
from app.config import settings

FILES = {"a.py": b"print(1)\n", "pkg/b.py": b"x = 2\n", "pkg/deep/c.py": b"y = 3\n"}


@pytest.fixture(scope="module")
def ws_env(tmp_path_factory):
    base = tmp_path_factory.mktemp("paths")
    mp = pytest.MonkeyPatch()
    mp.setattr(settings, "database_path", str(base / "t.sqlite3"))
    mp.setattr(settings, "workspace_dir", str(base / "ws"))
    storage.create_session("sess")
    conn = storage._connect()
    with conn:
        conn.execute("INSERT INTO projects (id, name, analysis) VALUES ('p', 'p', '{}')")
    conn.close()
    snap = {"file_hashes": {k: hashlib.sha256(v).hexdigest() for k, v in FILES.items()}}
    wid = workspace.create_workspace("p", "sess", dict(FILES), snap)
    other = workspace.create_workspace("p", "sess", dict(FILES), snap)
    yield wid, other
    mp.undo()


def _inside(child, parent) -> bool:
    c = os.path.normcase(os.path.realpath(child))
    p = os.path.normcase(os.path.realpath(parent))
    try:
        return os.path.commonpath([c, p]) == p and c != p
    except ValueError:  # different drives
        return False


FRAGMENTS = [
    "..", ".", "/", "\\", "//", "\\\\", "/etc/passwd", "C:", "C:\\", "c:/", "Z:foo", "\\\\srv\\share",
    "\\\\?\\C:\\x", "\\\\?\\UNC\\s\\x", "\x00", "a\x00b", "a.py:stream", "a.py::$DATA", "name.", "name ",
    "a.py.", "a.py ", "CON", "NUL", "aux.txt", "COM1", "LPT1", "PRN", "a", "pkg", "b.py", "a.py", "deep",
    "é", "文件", "\u202e", "\uff0e\uff0e", "\u2025", "%2e%2e", "~", "*", "?", "<", ">", "|", "\n", "\t",
    "x" * 300, "../" * 5, "..\\" * 5,
]
SEPARATORS = ["/", "\\", "", "/./", "//"]

hostile_paths = st.one_of(
    st.lists(st.sampled_from(FRAGMENTS), min_size=1, max_size=6).flatmap(
        lambda parts: st.lists(st.sampled_from(SEPARATORS), min_size=len(parts), max_size=len(parts)).map(
            lambda seps: "".join(p + s for p, s in zip(parts, seps))
        )
    ),
    st.text(max_size=40),
    st.text(alphabet="./\\:a ", max_size=30),
    st.integers(min_value=250, max_value=5000).map(lambda n: "a/" * (n // 2)),
)


def _assert_confined(wid, other, rel):
    working = Path(settings.workspace_dir).resolve() / wid / "working"
    try:
        result = workspace.resolve_path(wid, rel)
    except workspace.WorkspacePathError:
        return
    assert _inside(result, working), (rel, result)
    root = Path(settings.workspace_dir).resolve()
    assert not _inside(result, root / wid / "original")
    assert not _inside(result, root / other)


# Feature: resurrection-workshop, Property 2: Path confinement
# **Validates: Requirements 2.2, 4.2**
@hsettings(max_examples=300, deadline=None)
@given(rel=hostile_paths)
def test_property_path_confinement(ws_env, rel):
    wid, other = ws_env
    _assert_confined(wid, other, rel)


def test_regular_nested_file_resolves(ws_env):
    wid, _ = ws_env
    p = workspace.resolve_path(wid, "pkg/deep/c.py")
    working = Path(settings.workspace_dir).resolve() / wid / "working"
    assert _inside(p, working)
    assert workspace.read_working_file(wid, "pkg/deep/c.py") == b"y = 3\n"


def test_nonexistent_but_safe_path_resolves_inside_working(ws_env):
    wid, _ = ws_env
    p = workspace.resolve_path(wid, "new/dir/file.py")
    assert _inside(p, Path(settings.workspace_dir).resolve() / wid / "working")


@pytest.mark.parametrize("bad", ["../original/a.py", "pkg/../../original/a.py", "pkg/../a.py", "/a.py", "C:/a.py"])
def test_traversal_to_original_rejected(ws_env, bad):
    wid, _ = ws_env
    with pytest.raises(workspace.WorkspacePathError):
        workspace.resolve_path(wid, bad)


def test_unknown_workspace_rejected(ws_env):
    with pytest.raises(workspace.WorkspacePathError):
        workspace.resolve_path("not-a-uuid", "a.py")


def test_symlink_pointing_outside_is_rejected(ws_env, tmp_path):
    wid, _ = ws_env
    working = Path(settings.workspace_dir).resolve() / wid / "working"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"secret")
    link = working / "evil_link"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink creation not permitted: {exc}")
    try:
        for rel in ("evil_link", "evil_link/secret.txt", "evil_link/new.txt"):
            with pytest.raises(workspace.WorkspacePathError):
                workspace.resolve_path(wid, rel)
        with pytest.raises(workspace.WorkspacePathError):
            workspace.read_working_file(wid, "evil_link/secret.txt")
        with pytest.raises(workspace.WorkspacePathError):
            workspace.list_working_files(wid)
    finally:
        os.rmdir(link) if os.name == "nt" else os.unlink(link)


def test_file_symlink_pointing_outside_is_rejected(ws_env, tmp_path):
    wid, _ = ws_env
    working = Path(settings.workspace_dir).resolve() / wid / "working"
    target = tmp_path / "secret.txt"
    target.write_bytes(b"secret")
    link = working / "file_link.py"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink creation not permitted: {exc}")
    try:
        with pytest.raises(workspace.WorkspacePathError):
            workspace.read_working_file(wid, "file_link.py")
    finally:
        os.unlink(link)


@pytest.mark.skipif(os.name != "nt", reason="junctions exist only on Windows")
def test_junction_pointing_outside_is_rejected(ws_env, tmp_path):
    wid, _ = ws_env
    working = Path(settings.workspace_dir).resolve() / wid / "working"
    outside = tmp_path / "outside_j"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"secret")
    junction = working / "evil_junction"
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)], capture_output=True, text=True
    )
    if proc.returncode != 0 or not junction.exists():
        pytest.skip(f"mklink /J failed: {proc.stdout.strip()} {proc.stderr.strip()}")
    try:
        for rel in ("evil_junction", "evil_junction/secret.txt", "evil_junction/new.txt"):
            with pytest.raises(workspace.WorkspacePathError):
                workspace.resolve_path(wid, rel)
        with pytest.raises(workspace.WorkspacePathError):
            workspace.read_working_file(wid, "evil_junction/secret.txt")
        with pytest.raises(workspace.WorkspacePathError):
            workspace.list_working_files(wid)
    finally:
        os.rmdir(junction)  # removes only the junction, never the target contents
    assert (outside / "secret.txt").read_bytes() == b"secret"
    assert workspace.list_working_files(wid) == sorted(FILES)
