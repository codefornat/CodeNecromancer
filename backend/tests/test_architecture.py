from pathlib import Path

from fastapi.testclient import TestClient

from app import storage
from app.analysis import analyze
from app.architecture import cycle_groups
from app.config import settings
from app.main import app
from app.routers.projects import DEMO_PATH


def architecture(files):
    return analyze(files)["architecture"]


def test_internal_imports_and_metrics():
    result = architecture({"main.py": b"import helper as h\nfrom helper import C\n", "helper.py": b'"""Helper."""\nclass C:\n    def run(self):\n        if True:\n            pass\n'})
    assert {(item["source"], item["target"]) for item in result["internal_dependencies"]} == {("main.py", "helper.py")}
    helper = next(item for item in result["modules"] if item["module"] == "helper")
    assert helper["functions"] == 1 and helper["classes"] == 1
    assert helper["complexity_max"] == 2
    assert helper["finding_count"] == 2
    assert helper["incoming"] == 1 and helper["outgoing"] == 0


def test_relative_imports_and_cycles():
    result = architecture({"pkg/__init__.py": b"", "pkg/a.py": b"from . import b\n", "pkg/b.py": b"from .a import f\ndef f():\n    pass\n"})
    assert result["cycles"] == [["pkg/a.py", "pkg/b.py"]]
    assert any(item["circular"] for item in result["internal_dependencies"])
    assert not any(group == ["pkg/__init__.py"] for group in result["cycles"])


def test_parent_relative_and_namespace_packages():
    result = architecture({"pkg/value.py": b"value = 1", "pkg/sub/mod.py": b"from ..value import value"})
    assert result["modules"][0]["module"] == "pkg.sub.mod"
    assert any(item["target"] == "pkg/value.py" for item in result["internal_dependencies"])
    assert result["unresolved_imports"] == []


def test_external_and_unresolved_imports():
    result = architecture({"pkg/__init__.py": b"", "pkg/a.py": b"import requests\nimport os\nimport pkg.missing\nfrom . import unknown\nfrom ...escape import x\n"})
    assert {item["import_name"] for item in result["external_references"]} == {"requests", "os"}
    assert all(item["status"] == "external_reference" for item in result["external_references"])
    assert {item["import_name"] for item in result["unresolved_imports"]} == {"pkg.missing", "pkg.unknown", "...escape"}


def test_empty_single_syntax_error_and_self_cycle():
    assert architecture({})["summary"]["modules"] == 0
    single = architecture({"alone.py": b"def f():\n    pass\n"})
    assert single["modules"][0]["isolated"] is True
    invalid = architecture({"bad.py": b"def f(:"})["modules"][0]
    assert invalid["functions"] is None and invalid["isolated"] is False
    assert architecture({"selfref.py": b"import selfref"})["cycles"] == [["selfref.py"]]


def test_src_wrapper_inventory_and_ambiguous_modules():
    result = architecture({"repo/README.md": b"docs", "repo/src/pkg/__init__.py": b"", "repo/src/pkg/main.py": b"from . import helper", "repo/src/pkg/helper.py": b""})
    assert "repo/src/pkg" in result["directories"]
    assert any(item["module"] == "pkg.main" for item in result["modules"])
    assert len(result["files"]) == 4
    ambiguous = architecture({"src/a.py": b"", "a.py": b"", "main.py": b"import a"})
    assert ambiguous["unresolved_imports"][0]["reason"] == "Ambiguous module identifier"


def test_cycle_algorithm_handles_long_chains():
    graph = {str(i): {str(i + 1)} for i in range(1500)}
    graph["1500"] = {"0"}
    assert len(cycle_groups(graph)[0]) == 1501


def test_architecture_persistence_and_legacy(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    analysis = analyze({"one.py": b"pass"})
    current = storage.create_project("Current", analysis)
    legacy_analysis = {key: value for key, value in analysis.items() if key != "architecture"}
    legacy = storage.create_project("Legacy", legacy_analysis)
    with TestClient(app) as client:
        response = client.get(f"/api/projects/{current['id']}/architecture")
        assert response.status_code == 200
        assert response.json()["architecture"] == analysis["architecture"]
        old = client.get(f"/api/projects/{legacy['id']}/architecture").json()
        assert old["available"] is False and old["architecture"] is None
        assert "Reimport" in old["message"]
        assert storage.get_project(legacy["id"])["analysis"] == legacy_analysis
        assert client.get("/api/projects/missing/architecture").status_code == 404


def test_demo_generates_real_architecture():
    files = {path.relative_to(DEMO_PATH).as_posix(): path.read_bytes() for path in Path(DEMO_PATH).rglob('*') if path.is_file()}
    result = analyze(files)
    assert result["architecture"]["cycles"]
    assert result["architecture"]["summary"]["external_references"] > 0
    assert result["architecture"]["summary"]["isolated_modules"] > 0
    assert any(item["category"] == "complexity" for item in result["findings"])
