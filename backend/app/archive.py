"""Bounded, read-only ZIP import. Archive members are never written to disk."""

import io
import re
import stat
import unicodedata
import zipfile
import zlib
from pathlib import PurePosixPath

from app.config import settings

class UnsafeArchive(ValueError):
    """Rejected archive. `code` is machine-readable: invalid_name, name_collision, path_too_long,\n    archive_too_many_files, archive_uncompressed_too_large or None."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
SHORT_NAME = re.compile(r"^[^~]{1,6}~\d+(\.[^.]{0,3})?$")


TEXT_NAMES = {"readme", "readme.md", "readme.rst", "readme.txt", "requirements.txt", "pyproject.toml", "setup.cfg", "setup.py", "pipfile", "poetry.lock", "uv.lock"}


def _safe_name(name: str) -> bool:
    if not name or "\\" in name or any(ord(char) < 32 for char in name) or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return False
    parts = PurePosixPath(name).parts
    if not (bool(parts) and all(part not in ("", ".", "..") for part in name.rstrip("/").split("/"))):
        return False
    return all(_safe_segment(part) for part in name.rstrip("/").split("/"))


def _safe_segment(part: str) -> bool:
    if ":" in part or part.endswith((".", " ")) or SHORT_NAME.match(part):
        return False
    return part.split(".", 1)[0].rstrip(" ").upper() not in RESERVED_NAMES


def read_archive(data: bytes, max_files: int, max_uncompressed: int) -> dict[str, bytes]:
    """Validate every member, then read only source and metadata text within limits."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise UnsafeArchive("Invalid ZIP archive") from exc
    with archive:
        infos = archive.infolist()
        files: dict[str, bytes] = {}
        seen: set[str] = set()
        total = 0
        count = 0
        for info in infos:
            name = info.filename
            if not _safe_name(name):
                raise UnsafeArchive("Unsafe archive path", "invalid_name")
            if len(name.rstrip("/")) > settings.max_path_length:
                raise UnsafeArchive("Archive path is too long", "path_too_long")
            key = unicodedata.normalize("NFC", name.rstrip("/")).casefold()
            if key in seen:
                raise UnsafeArchive("Duplicate archive path", "name_collision")
            seen.add(key)
            mode = (info.external_attr >> 16) & 0xFFFF
            kind = stat.S_IFMT(mode)
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR) or (kind == stat.S_IFDIR and not info.is_dir()):
                raise UnsafeArchive("Links and special files are not allowed")
            if info.flag_bits & 1:
                raise UnsafeArchive("Encrypted files are not allowed")
            if info.is_dir():
                continue
            count += 1
            total += info.file_size
            if count > max_files:
                raise UnsafeArchive("Archive contains too many files", "archive_too_many_files")
            if total > max_uncompressed:
                raise UnsafeArchive("Archive uncompressed size is too large", "archive_uncompressed_too_large")
            if info.file_size < 0 or info.compress_size < 0:
                raise UnsafeArchive("Invalid archive member size")
            base = PurePosixPath(name).name.lower()
            if not (base.endswith(".py") or base in TEXT_NAMES):
                raise UnsafeArchive("Archive contains an unsupported file type")
            try:
                with archive.open(info) as member:
                    content = member.read(info.file_size + 1)
            except (zipfile.BadZipFile, RuntimeError, OSError, EOFError, NotImplementedError, zlib.error) as exc:
                raise UnsafeArchive("Corrupt archive member") from exc
            if len(content) != info.file_size or b"\x00" in content:
                raise UnsafeArchive("Invalid or binary archive member")
            files[name] = content
        if not files:
            raise UnsafeArchive("Archive contains no supported files")
        return files
