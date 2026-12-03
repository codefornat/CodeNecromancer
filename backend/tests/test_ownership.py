"""Focused session-ownership tests (full parametrised Property 9 test is a separate task)."""
import pytest
from fastapi.testclient import TestClient

from app import storage
from app.analysis import analyze
from app.config import settings
from app.main import app
from tests.test_phase2a import archive_bytes

ZIP = {"Content-Type": "application/zip"}
FILES = {"a.py": b"def f():\n    pass\n"}


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))


@pytest.fixture
def clients():
    with TestClient(app) as a, TestClient(app) as b:
        yield a, b


def upload(client, name="p"):
    response = client.post(f"/api/projects?name={name}", content=archive_bytes(FILES), headers=ZIP)
    assert response.status_code == 201
    return response.json()["id"]


def version(client, parent, name="v"):
    response = client.post(f"/api/projects/{parent}/versions?name={name}", content=archive_bytes(FILES), headers=ZIP)
    assert response.status_code == 201
    return response.json()["id"]


def project_endpoints(pid):
    return [
        ("GET", f"/api/projects/{pid}/analysis"),
        ("GET", f"/api/projects/{pid}/architecture"),
        ("GET", f"/api/projects/{pid}/versions"),
        ("POST", f"/api/projects/{pid}/recovery-plan"),
        ("GET", f"/api/projects/{pid}/recovery-plan"),
        ("POST", f"/api/projects/{pid}/recovery-plan/x/progress"),
        ("POST", f"/api/projects/{pid}/versions?name=v"),
        ("DELETE", f"/api/projects/{pid}"),
    ]


def call(client, method, url):
    kwargs = {"json": {"completed_ids": []}} if url.endswith("/progress") else {}
    if url.endswith("name=v"):
        kwargs = {"content": archive_bytes(FILES), "headers": ZIP}
    return client.request(method, url, **kwargs)


def test_cross_session_404_identical_to_missing(clients):
    a, b = clients
    pid = upload(a)
    for method, url in project_endpoints(pid):
        missing = call(b, method, url.replace(pid, "00000000-0000-0000-0000-000000000000"))
        denied = call(b, method, url)
        assert denied.status_code == missing.status_code == 404, url
        assert denied.content == missing.content, url
    assert a.get(f"/api/projects/{pid}/analysis").status_code == 200


def test_comparison_and_report_need_both_ids_owned(clients):
    a, b = clients
    original = upload(a)
    recovered = version(a, original)
    other = upload(b, "b")
    base = f"/api/projects/{original}/comparisons"
    assert a.get(f"{base}/{recovered}").status_code == 200
    assert a.get(f"{base}/{recovered}/report").status_code in (200, 409)
    missing = a.get(f"{base}/00000000-0000-0000-0000-000000000000")
    for client, url in [(b, f"{base}/{recovered}"), (b, f"{base}/{recovered}/report"),
                        (a, f"{base}/{other}"), (a, f"{base}/{other}/report")]:
        denied = client.get(url)
        assert denied.status_code == 404 and denied.content == missing.content


def test_version_requires_owned_parent_and_records_owner(clients):
    a, b = clients
    original = upload(a)
    assert b.post(f"/api/projects/{original}/versions?name=v", content=archive_bytes(FILES), headers=ZIP).status_code == 404
    child = version(a, original)
    assert storage.get_owner("project", child) is not None
    assert b.get(f"/api/projects/{child}/analysis").status_code == 404
    assert [v["id"] for v in a.get(f"/api/projects/{original}/versions").json()["versions"]] == [original, child]


def test_list_filtering_and_delete(clients):
    a, b = clients
    pa, pb = upload(a), upload(b)
    assert [p["id"] for p in a.get("/api/projects").json()] == [pa]
    assert [p["id"] for p in b.get("/api/projects").json()] == [pb]
    assert b.delete(f"/api/projects/{pa}").status_code == 404
    assert a.delete(f"/api/projects/{pa}").status_code == 204
    assert storage.get_owner("project", pa) is None


@pytest.mark.parametrize("mode,legacy_status", [("local", 200), ("public", 404)])
def test_legacy_records_by_mode(clients, monkeypatch, mode, legacy_status):
    a, b = clients
    legacy = storage.create_project("legacy", analyze(FILES))["id"]
    mine = upload(a)
    monkeypatch.setattr(settings, "deployment_mode", mode)
    assert a.get(f"/api/projects/{legacy}/analysis").status_code == legacy_status
    listed = {p["id"] for p in a.get("/api/projects").json()}
    assert (legacy in listed) == (mode == "local")
    assert mine in listed
    other = {p["id"] for p in b.get("/api/projects").json()}
    assert mine not in other and (legacy in other) == (mode == "local")


def test_demo_resurrection_owned_by_caller(clients):
    a, b = clients
    response = a.post("/api/demo/resurrection")
    assert response.status_code == 201
    ids = [response.json()["original"]["id"], response.json()["recovered"]["id"]]
    assert {p["id"] for p in a.get("/api/projects").json()} == set(ids)
    assert b.get(f"/api/projects/{ids[0]}/analysis").status_code == 404
    assert a.get("/api/demo/analysis").status_code == 200
