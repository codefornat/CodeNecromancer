"""Diff rows (task 5.1) and the repair diff endpoint."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, strategies as st

from app import sessions
from app.config import settings
from app.main import app
from app.repairs import store
from app.repairs.diff import MAX_ROWS, diff_rows
from app.repairs.models import Repair
from tests.test_phase2a import archive_bytes
from tests.test_workshop_properties_apply import workshop_env

ZIP = {"Content-Type": "application/zip"}
SRC = b"a = 1\nb = 2\nimport os\nc = 3\nd = 4\ne = 5\n"


def kinds(rows):
    return [r["kind"] for r in rows]


def test_basic_kinds_and_numbers():
    rows, truncated = diff_rows("a\nb\nc\n", "a\nB\nc\nd\n")
    assert not truncated
    assert kinds(rows) == ["unchanged", "changed", "unchanged", "added"]
    assert rows[1] == {"left_line": 2, "right_line": 2, "kind": "changed", "left_text": "b", "right_text": "B"}
    assert rows[3]["left_line"] is None and rows[3]["right_text"] == "d"


def test_removed_and_empty_inputs():
    rows, _ = diff_rows("import os\n", "")
    assert rows == [{"left_line": 1, "right_line": None, "kind": "removed", "left_text": "import os", "right_text": None}]
    assert diff_rows("", "") == ([], False)
    assert kinds(diff_rows("", "x\n")[0]) == ["added"]


def test_crlf_text_is_stripped_and_missing_final_newline_is_a_change():
    rows, _ = diff_rows("a\r\nb\r\n", "a\r\nb\r\n")
    assert [r["left_text"] for r in rows] == ["a", "b"] and set(kinds(rows)) == {"unchanged"}
    assert kinds(diff_rows("x", "x\n")[0]) == ["changed"]


def test_odd_input_does_not_raise():
    assert diff_rows(None, 5)[0]  # type: ignore[arg-type]
    assert diff_rows("a", "b", start_line=-4)[0][0]["left_line"] == 1


def test_rows_are_capped():
    rows, truncated = diff_rows("", "x\n" * (MAX_ROWS + 50))
    assert truncated and len(rows) == MAX_ROWS


@given(st.text(max_size=200), st.text(max_size=200))
def test_property_rows_reconstruct_both_sides(a, b):
    rows, truncated = diff_rows(a, b)
    assert not truncated
    left = [r["left_text"] for r in rows if r["left_text"] is not None]
    right = [r["right_text"] for r in rows if r["right_text"] is not None]
    assert left == [x.rstrip("\r\n") for x in a.splitlines(keepends=True)]
    assert right == [x.rstrip("\r\n") for x in b.splitlines(keepends=True)]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    monkeypatch.setattr(settings, "workspace_dir", str(tmp_path / "ws"))
    sessions.reset_rate_limits()


@pytest.fixture
def clients():
    with TestClient(app) as a, TestClient(app) as b:
        yield a, b


def make_repair(workspace_id: str, **over) -> Repair:
    data = dict(
        id=str(uuid4()), workspace_id=workspace_id, rule_id="import.unused", symbol_id="os", file="a.py", line=3,
        kind="unused_import", original_code="import os\n", proposed_code="", explanation="unused", risk="low",
        expected_benefit="cleaner", behaviour_impact="none_expected",
        validation={"syntax": "passed", "structural": "passed"}, source="deterministic", base_sha256="a" * 64,
    )
    data.update(over)
    return Repair.model_validate(data)


def upload(client):
    response = client.post("/api/workshop/workspace?name=w", content=archive_bytes({"a.py": SRC}), headers=ZIP)
    assert response.status_code == 201, response.text
    return response.json()["workspace_id"]



def test_diff_endpoint_without_matching_file_shows_region_only(clients):
    a, b = clients
    repair = store.insert_repair(make_repair(upload(a), line=99))
    body = a.get(f"/api/workshop/repairs/{repair.id}/diff").json()
    assert [r["kind"] for r in body["rows"]] == ["removed"] and body["region_only"] is True
    foreign = b.get(f"/api/workshop/repairs/{repair.id}/diff")
    missing = b.get(f"/api/workshop/repairs/{uuid4()}/diff")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json() == {"detail": "Project not found"}


# --- full-file diffs from real engine repairs ------------------------------------------------

STUB_SRC = b"import sys\n\n\nclass OldThing:\n    value = 1\n\n\ndef recover(value):\n    return value\n"


def diff_of(env, repair_id):
    response = env.client.get(f"/api/workshop/repairs/{repair_id}/diff")
    assert response.status_code == 200, response.text
    return response.json()


def generate(env, kind, file=None):
    env.client.post(f"/api/workshop/projects/{env.project_id}/repairs/generate")
    return [r for r in env.repairs() if r.kind.value == kind and (file is None or r.file == file)]


def no_joined_statements(rows):
    for r in rows:
        for text in (r["left_text"], r["right_text"]):
            assert text is None or text.count("class ") + text.count("def ") + text.count("import ") <= 1, text


def test_docstring_stub_is_one_added_row_with_context_intact():
    with workshop_env({"s.py": STUB_SRC}) as env:
        repair = next(r for r in generate(env, "docstring_stub") if r.symbol_id and "OldThing" in r.proposed_code)
        body = diff_of(env, repair.id)
        rows = body["rows"]
        added = [r for r in rows if r["kind"] == "added"]
        assert len(added) == 1 and added[0]["left_line"] is None
        assert added[0]["right_text"] == '    """TODO: document class OldThing."""'
        i = rows.index(added[0])
        assert rows[i - 1]["left_text"] == "class OldThing:" and rows[i - 1]["kind"] == "unchanged"
        assert rows[i + 1]["left_text"] == "    value = 1"
        assert added[0]["right_line"] == rows[i - 1]["right_line"] + 1
        assert set(body) == {"repair_id", "file", "rows", "truncated"}
        no_joined_statements(rows)


def test_unused_import_removal_is_one_removed_row():
    with workshop_env({"a.py": b"import os\nx = 1\ny = 2\n"}) as env:
        repair = generate(env, "unused_import")[0]
        rows = diff_of(env, repair.id)["rows"]
        assert [r["kind"] for r in rows] == ["removed", "unchanged", "unchanged"]
        assert rows[0]["left_text"] == "import os" and rows[0]["right_text"] is None


def test_accepted_diff_equals_proposed_diff_and_notes_later_edits():
    with workshop_env({"s.py": STUB_SRC}) as env:
        repair = next(r for r in generate(env, "docstring_stub") if "OldThing" in r.proposed_code)
        before = diff_of(env, repair.id)
        assert env.client.post(f"/api/workshop/repairs/{repair.id}/accept").status_code == 200
        after = diff_of(env, repair.id)
        assert after["rows"] == before["rows"] and "current_file_differs" not in after
        no_joined_statements(after["rows"])
        env.modify("s.py", env.working.joinpath("s.py").read_bytes() + b"# later\n")
        assert diff_of(env, repair.id)["current_file_differs"] is True


def test_stub_in_crlf_file_has_no_carriage_returns_or_joined_lines():
    with workshop_env({"s.py": STUB_SRC.replace(b"\n", b"\r\n")}) as env:
        repair = next(r for r in generate(env, "docstring_stub") if "OldThing" in r.proposed_code)
        rows = diff_of(env, repair.id)["rows"]
        assert [r["kind"] for r in rows].count("added") == 1
        assert all("\r" not in (t or "") for r in rows for t in (r["left_text"], r["right_text"]))
        no_joined_statements(rows)


def test_added_final_newline_is_a_marked_change():
    with workshop_env({"b.py": b"x = 1\ny = 2"}) as env:
        repair = generate(env, "final_newline")[0]
        rows = diff_of(env, repair.id)["rows"]
        assert [r["kind"] for r in rows] == ["unchanged", "changed"]
        assert rows[1]["left_text"].startswith("y = 2") and "no newline" in rows[1]["left_text"]
        assert rows[1]["right_text"] == "y = 2"


def test_rolled_back_and_rejected_show_region_only():
    with workshop_env({"a.py": b"import os\nx = 1\ny = 2\n", "b.py": b"x = 1\ny = 2"}) as env:
        imp = generate(env, "unused_import")[0]
        fin = generate(env, "final_newline")[0]
        accept = env.client.post(f"/api/workshop/repairs/{imp.id}/accept", json={"confirm_behaviour_impact": True})
        assert accept.status_code == 200, accept.text
        assert env.client.post(f"/api/workshop/repairs/{imp.id}/rollback").status_code == 200
        assert env.client.post(f"/api/workshop/repairs/{fin.id}/reject").status_code == 200
        for repair in (imp, fin):
            body = diff_of(env, repair.id)
            assert body["region_only"] is True
            assert [r["left_text"] for r in body["rows"] if r["left_text"] is not None] == [
                x.rstrip("\r\n") for x in repair.original_code.splitlines(keepends=True)]


def test_ownership_404_unchanged_for_real_repairs():
    with workshop_env({"a.py": b"import os\nx = 1\n"}) as env, TestClient(app) as other:
        repair = generate(env, "unused_import")[0]
        foreign = other.get(f"/api/workshop/repairs/{repair.id}/diff")
        missing = other.get(f"/api/workshop/repairs/{uuid4()}/diff")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json() == {"detail": "Project not found"}
