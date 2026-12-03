import io
import stat
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.analysis import analyze
from app.archive import UnsafeArchive, _safe_name, read_archive
from app.config import settings
from app.main import app


def archive_bytes(files: dict[str, bytes], modes: dict[str, int] | None = None) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            if modes and name in modes:
                info.create_system = 3
                info.external_attr = modes[name] << 16
            archive.writestr(info, content)
    return output.getvalue()


@pytest.mark.parametrize("name", ["../escape.py", "/absolute.py", "C:/drive.py", "a/../b.py"])
def test_unsafe_paths_rejected(name: str) -> None:
    with pytest.raises(UnsafeArchive):
        read_archive(archive_bytes({name: b"pass"}), 10, 1000)


def test_backslash_path_rejected() -> None:
    # ZipInfo normalizes backslashes to slashes on Windows before writing.
    assert not _safe_name("folder\\evil.py")


def test_symlinks_and_unsafe_files_rejected() -> None:
    with pytest.raises(UnsafeArchive):
        read_archive(archive_bytes({"link.py": b"target"}, {"link.py": stat.S_IFLNK | 0o777}), 10, 1000)
    with pytest.raises(UnsafeArchive):
        read_archive(archive_bytes({"run.exe": b"MZ"}), 10, 1000)


def test_archive_limits() -> None:
    with pytest.raises(UnsafeArchive):
        read_archive(archive_bytes({"a.py": b"pass", "b.py": b"pass"}), 1, 1000)
    with pytest.raises(UnsafeArchive):
        read_archive(archive_bytes({"a.py": b"x" * 1000}), 10, 100)


def test_import_never_executes_source(tmp_path) -> None:
    marker = tmp_path / "executed.txt"
    source = f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n".encode()
    files = read_archive(archive_bytes({"payload.py": source}), 10, 1000)
    result = analyze(files)
    assert result["metrics"]["python_file_count"] == 1
    assert not marker.exists()


def test_analysis_metrics_and_scoring() -> None:
    files = {
        "README.md": b"hello",
        "requirements.txt": b"# empty",
        "test_example.py": b"def test_ok():\n    pass\n",
        "module.py": b"import os\n\nclass C:\n    def f(self, x):\n        if x and x > 1:\n            return 1\n        return 0\n",
        "broken.py": b"def bad(:\n    pass\n",
    }
    result = analyze(files)
    metrics = result["metrics"]
    assert metrics["python_file_count"] == 3
    assert metrics["syntax_errors"] == 1
    assert metrics["functions"] == 2
    assert metrics["classes"] == 1
    assert metrics["imports"] == ["os"]
    assert metrics["readme_present"] is True
    assert metrics["test_file_present"] is True
    assert any(item["category"] == "syntax" and item["file"] == "broken.py" for item in result["findings"])
    assert result["score"]["components"]["syntax"] == pytest.approx(66.6667, abs=0.001)
    assert result["score"]["value"] == pytest.approx(80.42, abs=0.01)


def test_unavailable_scores_normalize() -> None:
    result = analyze({"README.md": b"hello"})
    assert result["score"]["unavailable_metrics"] == ["syntax", "code_quality", "complexity"]
    assert result["score"]["normalized_weights"]["documentation"] == 0.5
    assert result["score"]["value"] == 50


def test_upload_persistence_and_delete(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    payload = archive_bytes({"README.md": b"demo", "a.py": b"def f():\n    pass\n"})
    with TestClient(app) as client:
        uploaded = client.post("/api/projects?name=Example", content=payload, headers={"Content-Type": "application/zip"})
        assert uploaded.status_code == 201
        project_id = uploaded.json()["id"]
        assert client.get("/api/projects").json()[0]["id"] == project_id
        analysis = client.get(f"/api/projects/{project_id}/analysis")
        assert analysis.status_code == 200
        assert analysis.json()["analysis"]["metrics"]["python_file_count"] == 1
        assert client.delete(f"/api/projects/{project_id}").status_code == 204
        assert client.get(f"/api/projects/{project_id}/analysis").status_code == 404


def test_upload_rejects_oversize_and_demo(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    monkeypatch.setattr(settings, "max_compressed_bytes", 10)
    with TestClient(app) as client:
        response = client.post("/api/projects?name=Bad", content=b"x" * 11, headers={"Content-Type": "application/zip"})
        assert response.status_code == 413
        demo = client.get("/api/demo/analysis")
        assert demo.status_code == 200
        assert demo.json()["analysis"]["metrics"]["syntax_errors"] == 1
