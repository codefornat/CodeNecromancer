"""Repair engine tests (tasks 3.7 and 3.10): generation, stale regeneration, risk rules and endpoints."""
import dataclasses
import hashlib
import socket
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import sessions, storage, workspace
from app.analysis import analyze
from app.config import settings
from app.main import app
from app.repairs import engine, store
from app.repairs.models import BehaviourImpact, DISCLAIMER, Repair, RepairKind, RepairStatus, Risk
from app.repairs.validator import validate_candidate
from tests.test_phase2a import archive_bytes

ZIP = {"Content-Type": "application/zip"}
MAIN = b"import os, sys\nimport json\n\n\ndef f(x):\n    return sys.argv  \n"
FILES = {
    "a.py": MAIN,
    "b.py": b"x = 1",
    "pkg/__init__.py": b"import os\n",
    "ok.py": b'"""Doc."""\n\n\nVALUE = 1\n',
    "README.md": b"hello  \n",
}
MISSING = {"detail": "Project not found"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    monkeypatch.setattr(settings, "workspace_dir", str(tmp_path / "ws"))
    sessions.reset_rate_limits()


@pytest.fixture
def clients():
    with TestClient(app) as a, TestClient(app) as b:
        yield a, b


def upload(client, files=None):
    response = client.post("/api/workshop/workspace?name=w", content=archive_bytes(files or FILES), headers=ZIP)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def ws(clients):
    return upload(clients[0])


def tree_hashes(directory: Path) -> dict[str, str]:
    return {
        p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.rglob("*")) if p.is_file()
    }


def root(ws_id: str) -> Path:
    return Path(settings.workspace_dir, ws_id)


def rewrite(ws_id: str, path: str, data: bytes) -> None:
    with workspace.workspace_mutation(ws_id) as handle:
        workspace.atomic_write(handle, path, data)


def by_kind(repairs, kind: RepairKind, file: str | None = None):
    return [r for r in repairs if r.kind is kind and (file is None or r.file == file)]


class TestGeneration:
    def test_generates_validated_repairs_for_every_kind(self, ws):
        repairs = engine.generate_repairs(ws["workspace_id"], "s")
        assert {r.kind for r in repairs} == set(RepairKind)
        assert all(r.status is RepairStatus.PROPOSED and r.source.value == "deterministic" for r in repairs)
        assert all(r.validation.syntax.value == "passed" and r.validation.structural.value == "passed" for r in repairs)
        assert all(r.validation.runtime == "not_verified" and not r.ai_generated for r in repairs)
        assert all(r.base_sha256 == hashlib.sha256(FILES[r.file]).hexdigest() for r in repairs)
        assert repairs.validation_failures == 0
        assert store.list_repairs(ws["workspace_id"]) == sorted(repairs, key=store._sort_key)

    def test_no_repair_without_a_finding(self, ws):
        repairs = engine.generate_repairs(ws["workspace_id"], "s")
        assert not [r for r in repairs if r.file in ("ok.py", "README.md", "pkg/__init__.py") and r.kind is not RepairKind.DOCSTRING_STUB]
        assert not [r for r in repairs if r.file in ("ok.py", "README.md")]
        assert not by_kind(repairs, RepairKind.UNUSED_IMPORT, "pkg/__init__.py")  # re-export file

    def test_deterministic_ordering_on_repeated_runs(self, ws):
        engine.generate_repairs(ws["workspace_id"], "s")
        first = [(r.file, r.line, r.kind, r.rule_id, r.symbol_id) for r in store.list_repairs(ws["workspace_id"])]
        again = [(r.file, r.line, r.kind, r.rule_id, r.symbol_id) for r in store.list_repairs(ws["workspace_id"])]
        assert first == again and first == sorted(first, key=lambda t: (t[0], t[1] or 0, t[2].value))

    def test_idempotent(self, ws):
        first = engine.generate_repairs(ws["workspace_id"], "s")
        second = engine.generate_repairs(ws["workspace_id"], "s")
        assert len(first) > 0 and len(second) == 0
        assert second.skipped_existing == len(first)
        assert len(store.list_repairs(ws["workspace_id"])) == len(first)

    def test_generation_proposes_only(self, ws):
        before = tree_hashes(root(ws["workspace_id"]) / "working")
        engine.generate_repairs(ws["workspace_id"], "s")
        assert tree_hashes(root(ws["workspace_id"]) / "working") == before

    def test_never_touches_original(self, ws):
        original = root(ws["workspace_id"]) / "original"
        before = tree_hashes(original)
        engine.generate_repairs(ws["workspace_id"], "s")
        rewrite(ws["workspace_id"], "a.py", MAIN + b"y = 2\n")
        engine.generate_repairs(ws["workspace_id"], "s")
        engine.regenerate_stale(ws["workspace_id"], "s")
        assert tree_hashes(original) == before

    def test_original_edits_do_not_affect_analysis(self, ws):
        # Analysis reads the working copy only: changing working/ changes the proposals.
        rewrite(ws["workspace_id"], "a.py", b'"""Doc."""\n')
        repairs = engine.generate_repairs(ws["workspace_id"], "s")
        assert not [r for r in repairs if r.file == "a.py"]

    def test_ai_is_rejected_with_clear_message(self, ws):
        with pytest.raises(Exception) as err:
            engine.generate_repairs(ws["workspace_id"], "s", use_ai=True)
        assert err.value.detail["code"] == "ai_repairs_unavailable"
        assert store.list_repairs(ws["workspace_id"]) == []

    def test_limit_truncates(self, ws, monkeypatch):
        monkeypatch.setattr(engine, "MAX_PROPOSED_REPAIRS", 2)
        repairs = engine.generate_repairs(ws["workspace_id"], "s")
        assert len(repairs) == 2 and repairs.truncated

    def test_last_activity_updated(self, ws):
        conn = storage._connect()
        conn.execute("UPDATE workspaces SET last_activity_at = '2000-01-01T00:00:00.000Z' WHERE id = ?", (ws["workspace_id"],))
        conn.commit()
        conn.close()
        engine.generate_repairs(ws["workspace_id"], "s")
        conn = storage._connect()
        value = conn.execute("SELECT last_activity_at FROM workspaces WHERE id = ?", (ws["workspace_id"],)).fetchone()[0]
        conn.close()
        assert value > "2020"

    def test_no_network_calls(self, ws, monkeypatch):
        def refuse(*args, **kwargs):
            raise AssertionError("network connection attempted")
        monkeypatch.setattr(socket.socket, "connect", refuse)
        monkeypatch.setattr(socket.socket, "connect_ex", refuse)
        assert len(engine.generate_repairs(ws["workspace_id"], "s")) > 0


class TestRiskAndBulk:
    def test_behaviour_impact_and_risk_assignment(self, ws):
        repairs = engine.generate_repairs(ws["workspace_id"], "s")
        for r in repairs:
            if r.kind is RepairKind.UNUSED_IMPORT:
                assert r.behaviour_impact is BehaviourImpact.POTENTIALLY_CHANGING and r.risk is Risk.MEDIUM
            else:
                assert r.behaviour_impact is BehaviourImpact.NONE_EXPECTED and r.risk is Risk.LOW
        assert all(r.documentation_stub == (r.kind is RepairKind.DOCSTRING_STUB) for r in repairs)

    def test_unused_import_multi_name_removes_one(self, ws):
        repairs = by_kind(engine.generate_repairs(ws["workspace_id"], "s"), RepairKind.UNUSED_IMPORT, "a.py")
        assert sorted(r.proposed_code for r in repairs) == ["", "import sys"]
        assert {r.original_code for r in repairs} == {"import os, sys", "import json"}

    def test_unused_import_with_all_is_high_risk(self, clients):
        created = upload(clients[0], {"m.py": b'"""Doc."""\nimport os\n__all__ = []\n'})
        repairs = by_kind(engine.generate_repairs(created["workspace_id"], "s"), RepairKind.UNUSED_IMPORT)
        assert [r.risk for r in repairs] == [Risk.HIGH]
        assert not engine.bulk_acceptable(repairs[0])

    def test_init_py_has_no_unused_import_repair(self, clients):
        created = upload(clients[0], {"pkg/__init__.py": b'"""Doc."""\nimport os\n'})
        assert engine.generate_repairs(created["workspace_id"], "s") == []

    def test_classify_risk_high_for_control_flow_or_signature(self, ws):
        cand = self_candidate(ws)
        assert engine.classify_risk(cand) in (Risk.LOW, Risk.MEDIUM)
        assert engine.classify_risk(cand, control_flow_change=True) is Risk.HIGH
        assert engine.classify_risk(cand, signature_change=True) is Risk.HIGH
        low_changing = dataclasses.replace(cand, risk=Risk.LOW, behaviour_impact=BehaviourImpact.POTENTIALLY_CHANGING)
        assert engine.classify_risk(low_changing) is Risk.MEDIUM

    def test_bulk_exclusion(self, ws):
        repairs = engine.generate_repairs(ws["workspace_id"], "s")
        for r in repairs:
            expected = r.kind is not RepairKind.UNUSED_IMPORT
            assert engine.bulk_acceptable(r) is expected
        high = repairs[0].model_copy(update={"risk": Risk.HIGH, "behaviour_impact": BehaviourImpact.NONE_EXPECTED})
        assert not engine.bulk_acceptable(high)
        changing = repairs[0].model_copy(update={"risk": Risk.LOW, "behaviour_impact": BehaviourImpact.POTENTIALLY_CHANGING})
        assert not engine.bulk_acceptable(changing)


def self_candidate(ws):
    from app.repairs.deterministic import find_candidates
    files = {p: (root(ws["workspace_id"]) / "working" / p).read_bytes() for p in ("a.py",)}
    findings = analyze(files)["findings"]
    return find_candidates("a.py", files["a.py"], findings)[0]


class TestValidation:
    def test_each_kind_fails_validation_when_candidate_does_something_else(self, ws):
        from app.repairs.deterministic import find_candidates
        files = {p: (root(ws["workspace_id"]) / "working" / p).read_bytes() for p in ("a.py", "b.py")}
        seen = set()
        for path, data in files.items():
            for cand in find_candidates(path, data, analyze(files)["findings"]):
                assert validate_candidate(cand, data)["ok"]
                bad = dataclasses.replace(cand, new_bytes=cand.new_bytes + b"y = 1\n" if cand.new_bytes.endswith(b"\n") else cand.new_bytes + b"\ny = 1\n")
                result = validate_candidate(bad, data)
                assert not result["ok"] and result["structural"].value == "failed", cand.kind
                seen.add(cand.kind)
        assert seen == set(RepairKind)

    def test_invalid_candidate_is_dropped_and_counted(self, ws, monkeypatch):
        real = engine.find_candidates
        injected = []

        def with_bad(path, source, findings):
            out = list(real(path, source, findings))
            if path == "b.py" and out:
                injected.append(dataclasses.replace(out[0], new_bytes=b"def (:\n", symbol_id="injected", rule_id=out[0].rule_id))
                out.append(injected[0])
            return out

        monkeypatch.setattr(engine, "find_candidates", with_bad)
        repairs = engine.generate_repairs(ws["workspace_id"], "s")
        assert injected and repairs.validation_failures == 1
        assert not [r for r in store.list_repairs(ws["workspace_id"]) if r.symbol_id == "injected"]
        assert len(store.list_repairs(ws["workspace_id"])) == len(repairs)


class TestStaleRegeneration:
    def test_modified_file_marks_stale_and_regenerates_new_ids(self, ws):
        wid = ws["workspace_id"]
        first = engine.generate_repairs(wid, "s")
        old_ids = {r.id for r in first if r.file == "a.py"}
        assert old_ids
        rewrite(wid, "a.py", MAIN + b"z = 3\n")
        result = engine.regenerate_stale(wid, "s")
        new_ids = {r.id for r in result["repairs"]}
        assert result["regenerated"] == len(new_ids) > 0 and not (new_ids & old_ids)
        assert result["dropped_no_finding"] == 0 and result["still_stale"] == 0
        rows = {r.id: r for r in store.list_repairs(wid)}
        assert all(rows[i].status is RepairStatus.STALE for i in old_ids)
        current = hashlib.sha256(MAIN + b"z = 3\n").hexdigest()
        assert all(rows[i].status is RepairStatus.PROPOSED and rows[i].base_sha256 == current for i in new_ids)
        # untouched files keep their proposals
        assert all(rows[r.id].status is RepairStatus.PROPOSED for r in first if r.file == "b.py")

    def test_dropped_when_finding_disappears(self, ws):
        wid = ws["workspace_id"]
        engine.generate_repairs(wid, "s")
        rewrite(wid, "b.py", b'"""Doc."""\nx = 1\n')
        result = engine.regenerate_stale(wid, "s")
        assert result["dropped_no_finding"] == 2 and result["regenerated"] == 0
        assert all(r.status is RepairStatus.STALE for r in store.list_repairs(wid) if r.file == "b.py")

    def test_regenerate_twice_does_not_duplicate(self, ws):
        wid = ws["workspace_id"]
        engine.generate_repairs(wid, "s")
        rewrite(wid, "a.py", MAIN + b"z = 3\n")
        first = engine.regenerate_stale(wid, "s")
        second = engine.regenerate_stale(wid, "s")
        assert first["regenerated"] > 0 and second["regenerated"] == 0

    def test_generate_marks_changed_proposals_stale(self, ws):
        wid = ws["workspace_id"]
        first = engine.generate_repairs(wid, "s")
        rewrite(wid, "b.py", b"x = 1\n")
        second = engine.generate_repairs(wid, "s")
        assert second.marked_stale == len(by_kind(first, RepairKind.FINAL_NEWLINE)) + len(by_kind(first, RepairKind.DOCSTRING_STUB, "b.py"))
        stale = store.list_repairs(wid, RepairStatus.STALE)
        assert {r.file for r in stale} == {"b.py"}


class TestApi:
    def test_generate_list_regenerate(self, clients, ws):
        a, _ = clients
        pid = ws["project_id"]
        generated = a.post(f"/api/workshop/projects/{pid}/repairs/generate", json={"use_ai": False})
        assert generated.status_code == 201, generated.text
        body = generated.json()
        assert body["disclaimer"] == DISCLAIMER and body["summary"]["created"] == len(body["repairs"]) > 0
        listed = a.get(f"/api/workshop/projects/{pid}/repairs").json()
        assert listed["repairs"] == body["repairs"] and listed["disclaimer"] == DISCLAIMER
        assert all(Repair.model_validate(r) for r in listed["repairs"])
        only_b = a.get(f"/api/workshop/projects/{pid}/repairs?file=b.py").json()["repairs"]
        assert only_b and {r["file"] for r in only_b} == {"b.py"}
        assert a.get(f"/api/workshop/projects/{pid}/repairs?status=stale").json()["repairs"] == []
        assert a.get(f"/api/workshop/projects/{pid}/repairs?status=bogus").status_code == 422
        again = a.post(f"/api/workshop/projects/{pid}/repairs/generate").json()  # empty body allowed
        assert again["summary"]["created"] == 0
        rewrite(ws["workspace_id"], "b.py", b"x = 1\n")
        regen = a.post(f"/api/workshop/projects/{pid}/repairs/regenerate-stale")
        assert regen.status_code == 201
        summary = regen.json()["summary"]
        assert summary["regenerated"] == 1 and summary["still_stale"] == 0 and summary["dropped_no_finding"] == 1
        assert len(regen.json()["repairs"]) == 1

    def test_use_ai_rejected(self, clients, ws):
        response = clients[0].post(f"/api/workshop/projects/{ws['project_id']}/repairs/generate", json={"use_ai": True})
        assert response.status_code == 400 and response.json()["code"] == "ai_repairs_unavailable"

    def test_reimport_required_for_legacy_project(self, clients):
        a, _ = clients
        legacy = storage.create_project("legacy", analyze(FILES))["id"]
        for method, suffix in (("POST", "/repairs/generate"), ("GET", "/repairs"), ("POST", "/repairs/regenerate-stale")):
            response = a.request(method, f"/api/workshop/projects/{legacy}{suffix}")
            assert response.status_code == 409 and response.json()["code"] == "reimport_required"

    def test_cross_session_404_identical_to_missing(self, clients, ws):
        _, b = clients
        missing = "00000000-0000-4000-8000-000000000000"
        for method, suffix in (("POST", "/repairs/generate"), ("GET", "/repairs"), ("POST", "/repairs/regenerate-stale")):
            other = b.request(method, f"/api/workshop/projects/{ws['project_id']}{suffix}")
            absent = b.request(method, f"/api/workshop/projects/{missing}{suffix}")
            assert (other.status_code, other.json()) == (404, MISSING) == (absent.status_code, absent.json())

    def test_public_unhealthy_isolation_503(self, clients, ws, monkeypatch):
        monkeypatch.setattr(settings, "deployment_mode", "public")
        monkeypatch.setattr(sessions, "isolation_healthy", lambda: False)
        for method, suffix in (("POST", "/repairs/generate"), ("GET", "/repairs"), ("POST", "/repairs/regenerate-stale")):
            response = clients[0].request(method, f"/api/workshop/projects/{ws['project_id']}{suffix}")
            assert response.status_code == 503 and response.json()["code"] == "isolation_unavailable"

    def test_no_decision_endpoints_exist(self, clients, ws):
        a, _ = clients
        for action in ("accept", "reject", "rollback"):
            assert a.post(f"/api/workshop/repairs/{ws['workspace_id']}/{action}").status_code in (404, 405)


class TestLocking:
    def test_concurrent_call_gets_workspace_busy(self, clients, ws, monkeypatch):
        a, _ = clients
        real = workspace.workspace_mutation
        monkeypatch.setattr(workspace, "workspace_mutation", lambda wid, **kw: real(wid, wait_seconds=0.1))
        pid = ws["project_id"]
        for method, suffix in (("POST", "/repairs/generate"), ("POST", "/repairs/regenerate-stale")):
            started, release = threading.Event(), threading.Event()

            def hold():
                with real(ws["workspace_id"]):
                    started.set()
                    release.wait(10)

            holder = threading.Thread(target=hold)
            holder.start()
            try:
                assert started.wait(5)
                response = a.request(method, f"/api/workshop/projects/{pid}{suffix}")
                assert response.status_code == 409 and response.json()["code"] == "workspace_busy"
            finally:
                release.set()
                holder.join()
        assert store.list_repairs(ws["workspace_id"]) == []

    def test_lock_released_after_failure(self, clients, ws, monkeypatch):
        a, _ = clients
        pid = ws["project_id"]
        calls = {"n": 0}
        real = engine.analyze

        def flaky(files):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return real(files)

        monkeypatch.setattr(engine, "analyze", flaky)
        with pytest.raises(RuntimeError):
            engine.generate_repairs(ws["workspace_id"], "s")
        conn = storage._connect()
        assert conn.execute("SELECT COUNT(*) FROM workspace_locks").fetchone()[0] == 0
        conn.close()
        ok = a.post(f"/api/workshop/projects/{pid}/repairs/generate")
        assert ok.status_code == 201 and ok.json()["summary"]["created"] > 0
