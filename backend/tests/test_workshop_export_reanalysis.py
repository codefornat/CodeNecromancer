"""Reanalysis, report and export tests for the Resurrection Workshop (task 6.5)."""
import io
import logging
import os
import subprocess
import uuid
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

from app import sessions, storage, workspace
from app.analysis import analyze
from app.comparison import compare_snapshots
from app.config import settings
from app.main import app
from app.repairs import store as repair_store
from app.repairs.models import (BehaviourImpact, Repair, RepairKind, RepairSource, RepairStatus, Risk,
                                Validation, ValidationStatus)
from tests.test_phase2a import archive_bytes

ZIP = {"Content-Type": "application/zip"}
SECRET = b"SECRET_MARKER_9f3a"
ORIGINAL = {"a.py": b"x = 1   \ndef f():\n    return 1\n", "pkg/b.py": b"y = 2\n"}
FIXED = {"a.py": b"x = 1\ndef f():\n    return 1\n", "pkg/b.py": b"y = 2\n"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    monkeypatch.setattr(settings, "workspace_dir", str(tmp_path / "ws"))
    sessions.reset_rate_limits()


@pytest.fixture
def clients():
    with TestClient(app) as a, TestClient(app) as b:
        yield a, b


def upload(client, files=ORIGINAL, name="demo repo"):
    response = client.post(f"/api/workshop/workspace?name={name}", content=archive_bytes(files), headers=ZIP)
    assert response.status_code == 201, response.text
    return response.json()


def write_working(workspace_id, path, data):
    with workspace.workspace_mutation(workspace_id) as handle:
        workspace.atomic_write(handle, path, data)


def insert_accepted(workspace_id, file="a.py"):
    base = workspace._sha256(ORIGINAL[file])
    repair = Repair(
        id=str(uuid.uuid4()), workspace_id=workspace_id, rule_id="format.trailing_whitespace", file=file, line=1,
        kind=RepairKind.TRAILING_WHITESPACE, original_code="x = 1   ", proposed_code="x = 1", explanation="strip",
        risk=Risk.LOW, expected_benefit="cleaner", behaviour_impact=BehaviourImpact.NONE_EXPECTED,
        validation=Validation(syntax=ValidationStatus.PASSED, structural=ValidationStatus.PASSED),
        source=RepairSource.DETERMINISTIC, status=RepairStatus.ACCEPTED, base_sha256=base,
    )
    repair_store.insert_repair(repair)


def applied(client):
    created = upload(client)
    write_working(created["workspace_id"], "a.py", FIXED["a.py"])
    insert_accepted(created["workspace_id"])
    return created


def names(data):
    return zipfile.ZipFile(io.BytesIO(data)).namelist()


# Feature: resurrection-workshop, Property 7
def test_property_7_export_deterministic_and_accepted_only(clients):
    """**Validates: Requirements 5.2, 5.4, 5.6, 5.7**"""
    a, _ = clients
    created = upload(a)
    pid = created["project_id"]

    @hsettings(max_examples=100, deadline=None)
    @given(body=st.text(alphabet="abcdef xyz", min_size=1, max_size=20).map(lambda s: s.strip() or "q"))
    def check(body):
        data = f"{body.replace(' ', '_')} = 1\n".encode()
        write_working(created["workspace_id"], "a.py", data)
        sessions.reset_rate_limits()
        first, second = a.get(f"/api/workshop/projects/{pid}/export"), a.get(f"/api/workshop/projects/{pid}/export")
        assert first.status_code == 200 and first.content == second.content
        archive = zipfile.ZipFile(io.BytesIO(first.content))
        assert archive.read("a.py") == data
        assert archive.read("pkg/b.py") == ORIGINAL["pkg/b.py"]
        assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in archive.infolist())

    check()


# Feature: resurrection-workshop, Property 8
@hsettings(max_examples=100, deadline=None)
@given(extra=st.integers(0, 3), trailing=st.booleans())
def test_property_8_compare_snapshots_stable(extra, trailing):
    """**Validates: Requirements 6.8, 6.9**"""
    body = "".join(f"def g{i}():\n    return {i}\n" for i in range(extra))
    before = analyze({"a.py": (body + "x = 1   \n").encode()})
    after = analyze({"a.py": (body + ("x = 1\n" if trailing else "x = 1   \n")).encode()})
    one, two = compare_snapshots(before, after, True), compare_snapshots(before, after, True)
    assert one == two
    for key in ("resolved", "persistent", "new"):
        assert one["findings"][key] == two["findings"][key]


def test_reanalyze_success_and_comparison(clients):
    a, _ = clients
    created = applied(a)
    pid = created["project_id"]
    before = a.get(f"/api/projects/{pid}/analysis").json()
    response = a.post(f"/api/workshop/projects/{pid}/reanalyze")
    assert response.status_code == 201, response.text
    rid = response.json()["recovered_project_id"]
    assert a.get(f"/api/projects/{pid}/analysis").json() == before  # original untouched
    plain = a.get(f"/api/projects/{pid}/comparisons/{rid}").json()
    assert "resurrection_progress" not in plain and "resurrection_progress" not in plain["comparison"]
    withp = a.get(f"/api/projects/{pid}/comparisons/{rid}?include_progress=true").json()
    assert withp["resurrection_progress"]["available"] is True
    assert "resurrection_progress" not in withp["comparison"]
    expected = analyze(FIXED)["score"]["value"] - analyze(ORIGINAL)["score"]["value"]
    assert withp["comparison"]["score"]["delta"] == pytest.approx(expected)


def test_reanalyze_requires_accepted_repair_and_ownership(clients):
    a, b = clients
    created = upload(a)
    pid = created["project_id"]
    refused = a.post(f"/api/workshop/projects/{pid}/reanalyze")
    assert refused.status_code == 409 and refused.json()["code"] == "no_accepted_repairs"
    insert_accepted(created["workspace_id"])
    assert b.post(f"/api/workshop/projects/{pid}/reanalyze").status_code == 404
    legacy = storage.create_project("legacy", analyze(ORIGINAL))["id"]
    assert a.post(f"/api/workshop/projects/{legacy}/reanalyze").json()["code"] == "reimport_required"


def test_reanalyze_and_export_refuse_degraded(clients):
    a, _ = clients
    created = applied(a)
    conn = storage._connect()
    with conn:
        conn.execute("UPDATE workspaces SET degraded = 1 WHERE id = ?", (created["workspace_id"],))
    conn.close()
    pid = created["project_id"]
    for response in (a.post(f"/api/workshop/projects/{pid}/reanalyze"), a.get(f"/api/workshop/projects/{pid}/export")):
        assert response.status_code == 409 and response.json()["code"] == "workspace_degraded"
        assert "zip" not in response.headers.get("content-type", "")
    diagnostic = a.get(f"/api/workshop/projects/{pid}/export?diagnostic=true")
    assert diagnostic.status_code == 409  # no diagnostic export is offered


def test_report_keys_labels_and_health_delta(clients):
    a, b = clients
    created = applied(a)
    pid = created["project_id"]
    rid = a.post(f"/api/workshop/projects/{pid}/reanalyze").json()["recovered_project_id"]
    report = a.get(f"/api/workshop/projects/{pid}/report?recovered_id={rid}").json()
    assert report["verification_type"] == "static_verification"
    assert any("Tests were not run" in item for item in report["what_was_not_verified"])
    assert any("syntax" in item.lower() for item in report["what_was_verified"])
    assert "docstring presence, not documentation quality" in report["documentation_stub_statement"]
    assert "Heuristic" in report["repair_disclaimer"]
    assert report["resurrection_progress"]["label"] == "Resurrection Progress (findings addressed)"
    original, recovered = analyze(ORIGINAL)["score"]["value"], analyze(FIXED)["score"]["value"]
    assert report["health_score"] == {"original": original, "recovered": recovered, "delta": recovered - original}
    assert "x = 1" not in str(report)
    markdown = a.get(f"/api/workshop/projects/{pid}/report?recovered_id={rid}&format=markdown")
    assert markdown.status_code == 200
    for text in ("What was verified", "What was NOT verified", "Resurrection Progress (findings addressed)", "Health Score", "Static_Verification"):
        assert text in markdown.text
    assert b.get(f"/api/workshop/projects/{pid}/report?recovered_id={rid}").status_code == 404
    assert a.get(f"/api/workshop/projects/{pid}/report?recovered_id={uuid.uuid4()}").status_code == 404


def test_export_zip_contents_headers_and_ownership(clients):
    a, b = clients
    created = applied(a)
    pid = created["project_id"]
    response = a.get(f"/api/workshop/projects/{pid}/export")
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == 'attachment; filename="demo-repo-recovered.zip"'
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.testzip() is None
    assert archive.namelist() == sorted(archive.namelist()) == ["a.py", "pkg/b.py"]
    assert archive.read("a.py") == FIXED["a.py"]  # accepted change present, original bytes absent
    for name in archive.namelist():
        assert not (name.startswith(("/", ".journal", "original")) or "\\" in name or ".." in name.split("/") or ":" in name)
    assert b.get(f"/api/workshop/projects/{pid}/export").status_code == 404


def test_export_too_large_413(clients, monkeypatch):
    a, _ = clients
    created = applied(a)
    monkeypatch.setattr(settings, "max_uncompressed_bytes", 5)
    response = a.get(f"/api/workshop/projects/{created['project_id']}/export")
    assert response.status_code == 413 and response.json()["code"] == "archive_too_large"


def test_logs_contain_no_source(clients, caplog):
    a, _ = clients
    files = {"a.py": b"token = '" + SECRET + b"'   \n"}
    created = upload(a, files)
    caplog.set_level(logging.DEBUG)
    a.get(f"/api/workshop/projects/{created['project_id']}/export")
    insert_accepted(created["workspace_id"])
    a.post(f"/api/workshop/projects/{created['project_id']}/reanalyze")
    assert SECRET.decode() not in caplog.text


def test_junction_in_working_is_refused(clients, tmp_path):
    a, _ = clients
    created = applied(a)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.py").write_bytes(b"leak = 1\n")
    link = Path(settings.workspace_dir) / created["workspace_id"] / "working" / "link"
    try:
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
        else:
            os.symlink(outside, link)
    except (subprocess.CalledProcessError, OSError):
        pytest.skip("cannot create a junction or symlink here")
    response = a.get(f"/api/workshop/projects/{created['project_id']}/export")
    assert response.status_code == 400 and response.json()["code"] == "invalid_path"
    assert b"leak" not in response.content
