import io
import re
import zipfile

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings as hsettings, strategies as st

from app.archive import UnsafeArchive, _safe_name, read_archive
from app.config import settings
from app.main import app


def zip_of(*names: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in names:
            info = zipfile.ZipInfo("x")
            info.filename = name
            archive.writestr(info, b"pass")
    return buffer.getvalue()


def code_for(*names: str) -> str | None:
    with pytest.raises(UnsafeArchive) as caught:
        read_archive(zip_of(*names), 10, 1000)
    return caught.value.code


@pytest.mark.parametrize(
    "name",
    [
        "con.py", "CON", "Nul.txt.py", "pkg/aux.py", "prn.py", "COM1.py", "com9.py", "lpt1.py", "LPT9.py",
        "bad.py.", "pkg./a.py", "pkg /a.py", "a.py ",
        "a:b.py", "a.py:stream", "C:/x.py", "dir:/x.py",
        "PROGRA~1/a.py", "abc~12.py", "ab~1.txt",
        "//?/C:/x.py", "/abs.py", "../x.py", "a/../b.py",
    ],
)
def test_invalid_names(name: str) -> None:
    assert code_for(name) == "invalid_name"


@pytest.mark.parametrize("name", ["a\\b.py", "\\\\?\\C:\\x.py", "\\\\?\\UNC\\h\\s.py"])
def test_backslash_and_extended_prefix_rejected(name: str) -> None:
    # zipfile rewrites os.sep on Windows when reading, so check the validator directly.
    assert not _safe_name(name)


def test_case_folded_duplicates_collide() -> None:
    assert code_for("a.py", "A.PY") == "name_collision"
    assert code_for("Pkg/m.py", "pkg/M.py") == "name_collision"


def test_path_too_long(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "max_path_length", 20)
    assert code_for("d" * 20 + "/a.py") == "path_too_long"
    assert read_archive(zip_of("d" * 5 + "/a.py"), 10, 1000)


def test_valid_names_still_accepted() -> None:
    files = read_archive(zip_of("pkg/__init__.py", "pkg/console.py", "README.md", "a~b.py"), 10, 1000)
    assert set(files) == {"pkg/__init__.py", "pkg/console.py", "README.md", "a~b.py"}


def test_upload_400_body_includes_code() -> None:
    with TestClient(app) as client:
        response = client.post("/api/projects?name=X", content=zip_of("con.py"), headers={"Content-Type": "application/zip"})
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_name" and "detail" in response.json()


RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])$", re.I)


@hsettings(max_examples=200, deadline=None)
@given(st.lists(st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=126), min_size=1, max_size=12), min_size=1, max_size=4))
def test_accepted_names_have_no_forbidden_constructs(segments: list[str]) -> None:
    name = "/".join(segments) + ".py" if not segments[-1].endswith(" ") else "/".join(segments)
    try:
        files = read_archive(zip_of(name), 10, 1000)
    except UnsafeArchive:
        return
    for accepted in files:
        assert "\\" not in accepted and ":" not in accepted and not accepted.startswith("/")
        assert len(accepted) <= settings.max_path_length
        for part in accepted.split("/"):
            assert part not in ("", ".", "..")
            assert not part.endswith((".", " "))
            assert not re.match(r"^[^~]{1,6}~\d+(\.[^.]{0,3})?$", part)
            assert not RESERVED.match(part.split(".", 1)[0].rstrip(" "))


def _limit_zip(count: int) -> bytes:
    return zip_of(*[f"f{i}.py" for i in range(count)])


def test_projects_upload_limit_codes_are_413(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "max_archive_files", 1)
    headers = {"Content-Type": "application/zip"}
    with TestClient(app) as client:
        response = client.post("/api/projects?name=X", content=_limit_zip(2), headers=headers)
        assert (response.status_code, response.json()["code"]) == (413, "archive_too_many_files")
        monkeypatch.setattr(settings, "max_archive_files", 10)
        monkeypatch.setattr(settings, "max_uncompressed_bytes", 5)
        response = client.post("/api/projects?name=X", content=_limit_zip(2), headers=headers)
        assert (response.status_code, response.json()["code"]) == (413, "archive_uncompressed_too_large")
        # name/path codes stay 400
        response = client.post("/api/projects?name=X", content=zip_of("con.py"), headers=headers)
        assert (response.status_code, response.json()["code"]) == (400, "invalid_name")


def test_demo_route_limit_code_is_413(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "max_archive_files", 1)
    with TestClient(app) as client:
        response = client.post("/api/demo/resurrection")
    assert (response.status_code, response.json()["code"]) == (413, "archive_too_many_files")

