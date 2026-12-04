"""Security and repository hygiene tests for the Resurrection Workshop (task 8.6).

Requirement 10 coverage map (criterion -> where it is tested). "M7" items are AI repairs (Milestone 7),
which is out of scope here and not implemented yet.

 10.1  P1-P8 Hypothesis      test_workshop_properties_apply.py (P1,P3,P4,P5), test_workshop_rollback.py (P6),
                             test_workshop_paths.py (P2), test_workshop_export_reanalysis.py (P7, P8; these two run
                             only 10 / 20 examples, below the required 100: GAP, not changed here)
 10.2  unit tests            test_repairs_engine.py / test_repairs_deterministic.py / test_repairs_validator.py,
                             test_workshop_apply_smoke.py (applier), test_workshop_export_reanalysis.py (exporter),
                             test_workshop_workspace.py (workspace manager)
 10.3  API success/validation/reimport_required
                             test_workshop_router.py, test_workshop_apply_api.py, test_repairs_engine.py and
                             test_workshop_reimport_required_on_every_project_route below
 10.4  traversal, absolute, symlink, drive, backslash, ADS, archive limits
                             test_phase2a.py, test_archive_names.py, test_workshop_paths.py, test_workshop_workspace.py
 10.5  full suite passes     not asserted by a test (run `pytest` in backend)
 10.6  P9-P11                P9 test_workshop_sessions.py, P10 test_workshop_recovery.py, P11 (AI patch validation): M7, UNCOVERED
 10.7  concurrent apply      test_workshop_apply_api.py::test_two_threads_*, test_busy_workspace_returns_409_*
 10.8  failure injection     test_workshop_recovery.py, test_workshop_apply_smoke.py::test_crash_after_replace_*
 10.9  session isolation     test_workshop_sessions.py, test_ownership.py, test_sessions_unit.py
 10.10 stale regen, global storage, max workspaces, body limit, TTL
                             test_workshop_apply_api.py::test_regenerate_stale_*, test_workshop_workspace.py::test_api_*
 10.11 AI host/redirect/redaction/patch rules: M7, UNCOVERED
 10.12 git check-ignore      this file (TestRepositoryHygiene)
 10.13 P12-P14               test_workshop_rollback.py (P12), test_workshop_fencing.py (P13), test_repairs_whitespace.py (P14)
 10.14 legacy vs granular IDs
                             test_rules_and_progress.py
 10.15 four interruption points, both ops, repeated reconciliation
                             test_workshop_recovery.py::test_crash_point_recovers_to_consistent_state, test_workshop_fencing.py (P13)
 10.16 fencing               test_workshop_fencing.py
 10.17 whitespace repairs    test_repairs_whitespace.py
 10.18 CSRF                  test_sessions_unit.py, test_workshop_sessions.py, test_workshop_main.py, test_workshop_startup.py
 10.19 concurrent quotas     test_workshop_quotas.py, test_workshop_workspace.py::test_concurrent_*
 10.20 Windows names/junctions
                             test_archive_names.py, test_workshop_paths.py, test_workshop_workspace.py (junction, 8.3, long path)
 10.21 progress formula      test_rules_and_progress.py
 10.22 source_immutable, source_integrity_error, reimport
                             test_workshop_router.py, test_workshop_workspace.py
 10.23 public startup        test_workshop_startup.py, test_workshop_main.py
 10.24 archive limit codes   test_archive_names.py, test_workshop_workspace.py::test_upload_archive_limits_via_api_*;
                             this file: test_archive_limit_codes_on_every_upload_route
"""
import ast
import io
import logging
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.testclient import TestClient as PlainClient

from app import sessions, storage, workspace
from app.analysis import analyze
from app.config import Settings, settings
from app.main import app
from tests.test_phase2a import archive_bytes

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "backend" / "app"
ZIP = {"Content-Type": "application/zip"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "projects.sqlite3"))
    monkeypatch.setattr(settings, "workspace_dir", str(tmp_path / "ws"))
    sessions.reset_rate_limits()


# --- (1) Repository hygiene -----------------------------------------------------------------------

def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, timeout=60)


@pytest.fixture(scope="module")
def git_available() -> None:
    if shutil.which("git") is None:
        pytest.skip("git executable is not available")
    probe = _git("rev-parse", "--is-inside-work-tree")
    if probe.returncode != 0:
        pytest.skip(f"not inside a git work tree: {probe.stderr.strip()}")


def _default_workspace_path() -> str:
    default = Settings(_env_file=None).workspace_dir  # relative defaults resolve against backend/
    path = Path(default)
    return path.relative_to(REPO).as_posix() if path.is_absolute() else (Path("backend") / path).as_posix()


def _ignored(path: str) -> bool:
    result = _git("check-ignore", "-q", "--no-index", path)
    assert result.returncode in (0, 1), result.stderr
    return result.returncode == 0


class TestRepositoryHygiene:
    IGNORED = [
        "backend/data/", "backend/data/projects.sqlite3", "backend/data/workspaces/x/working/a.py",
        "backend/data/projects.sqlite3-wal", "backend/other.sqlite3", "backend/.venv/pyvenv.cfg",
        "frontend/node_modules/pkg/index.js", ".env", ".env.local", "backend/.env", "pytest_output.txt",
    ]
    TRACKED = [
        "backend/.env.example", "frontend/.env.example", ".kiro/", ".kiro/hooks/x",
        ".kiro/steering/security.md", ".kiro/specs/resurrection-workshop/tasks.md",
    ]

    @pytest.mark.parametrize("path", IGNORED)
    def test_ignored_paths(self, git_available, path):
        assert _ignored(path), f"{path} should be ignored"

    def test_default_workspace_root_is_ignored(self, git_available):
        root = _default_workspace_path()
        assert _ignored(root + "/") and _ignored(root + "/abc/original/a.py"), root

    @pytest.mark.parametrize("path", TRACKED)
    def test_paths_that_must_stay_tracked_are_not_ignored(self, git_available, path):
        assert not _ignored(path), f"{path} must not be ignored"

    def test_index_contains_no_runtime_or_secret_artifacts(self, git_available):
        listing = _git("ls-files", "-z")
        assert listing.returncode == 0, listing.stderr
        offenders = []
        for path in filter(None, listing.stdout.split("\0")):
            parts = path.split("/")
            name = parts[-1].lower()
            if (name.startswith(".env") and name != ".env.example") or name.endswith((".sqlite", ".sqlite3", ".db", ".zip", ".pyc")) \
                    or ".venv" in parts or "node_modules" in parts or "__pycache__" in parts or path.startswith("backend/data/"):
                offenders.append(path)
        assert offenders == []


# --- (2) Logs contain no content, file names or secrets ---------------------------------------------

MARKER = "sk-MARKER-7e1d9c"
UNIQUE_LINE = 'UNIQUE_TEXT_LINE = "uniq-src-4b2a"'
FILE_NAMES = ["zq_unique_name_91c.py", "pkgzq_dir_5d/inner_zq_file_3c.py"]
LOG_FILES = {
    FILE_NAMES[0]: f'API_KEY = "{MARKER}"   \n{UNIQUE_LINE}\n\n\ndef frobnicate_zq():\n    return 1\n'.encode(),
    FILE_NAMES[1]: b"import os\nvalue_zq = 2   \n",
}
SESSION_SECRET = "zq-session-secret-" + "k" * 30


def _record_text(record: logging.LogRecord) -> str:
    try:
        message = record.getMessage()
    except Exception:  # a malformed record is still scanned through its raw parts
        message = str(record.msg)
    exc = logging.Formatter().formatException(record.exc_info) if record.exc_info else ""
    return "\n".join([message, str(record.msg), repr(record.args), record.exc_text or "", exc])


def test_logs_never_contain_content_names_or_secrets(caplog, monkeypatch):
    monkeypatch.setattr(settings, "session_secret", SecretStr(SESSION_SECRET))
    monkeypatch.setattr(settings, "workspace_ttl_seconds", 1)
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)

    with TestClient(app) as client:
        csrf = client.get("/api/session").json()["csrf_token"]
        token = client.cookies.get(sessions.SESSION_COOKIE)
        assert token and csrf
        created = client.post("/api/workshop/workspace?name=proj", content=archive_bytes(LOG_FILES), headers=ZIP)
        assert created.status_code == 201, created.text
        pid = created.json()["project_id"]
        base = f"/api/workshop/projects/{pid}"

        assert client.post(f"{base}/repairs/generate").status_code == 201
        proposed = [r for r in client.get(f"{base}/repairs").json()["repairs"] if r["status"] == "proposed"]
        first = next(r for r in proposed if r["kind"] == "trailing_whitespace")
        assert client.post(f"/api/workshop/repairs/{first['id']}/accept", json={}).status_code == 200
        assert client.post(f"/api/workshop/repairs/{first['id']}/rollback").status_code == 200
        assert client.post(f"{base}/repairs/generate").status_code == 201
        again = [r for r in client.get(f"{base}/repairs").json()["repairs"]
                 if r["status"] == "proposed" and r["behaviour_impact"] != "potentially_changing"]
        assert again
        assert client.post(f"/api/workshop/repairs/{again[0]['id']}/accept", json={}).status_code == 200
        export = client.get(f"{base}/export")
        assert export.status_code == 200 and export.headers["content-type"] == "application/zip"
        assert client.post(f"{base}/reanalyze").status_code == 201

        result = workspace.run_cleanup_pass(now=time.time() + 10 * 86_400)
        assert result["bytes"] > 0  # the pass really deleted the workspace

    forbidden = {
        "secret marker": MARKER, "source text": "uniq-src-4b2a", "source identifier": "frobnicate_zq",
        "session token": token, "session token hash": sessions.hash_token(token), "csrf token": csrf,
        "session secret": SESSION_SECRET,
        **{f"file name {n}": n for n in FILE_NAMES},
        **{f"file base name {n}": Path(n).name for n in FILE_NAMES},
        "directory name": "pkgzq_dir_5d",
    }
    assert caplog.records, "expected log output at DEBUG"
    for record in caplog.records:
        text = _record_text(record)
        for label, value in forbidden.items():
            assert value not in text, f"{label} leaked in log from {record.name}: {text[:200]!r}"


# --- (3) Security headers on every kind of Workshop response ----------------------------------------

def assert_secure_headers(response) -> None:
    assert "default-src 'self'" in response.headers.get("content-security-policy", ""), response.status_code
    assert response.headers.get("x-content-type-options") == "nosniff", response.status_code
    assert response.headers.get("x-frame-options") == "DENY", response.status_code


MISSING = "00000000-0000-4000-8000-000000000000"


def test_security_headers_on_success_error_and_export_responses(monkeypatch):
    with TestClient(app) as client, PlainClient(app) as plain:
        files = {"a.py": b"x = 1   \n"}
        created = client.post("/api/workshop/workspace?name=h", content=archive_bytes(files), headers=ZIP)
        assert created.status_code == 201
        pid = created.json()["project_id"]
        base = f"/api/workshop/projects/{pid}"
        legacy = storage.create_project("legacy", analyze({"a.py": b"x = 1\n"}))["id"]

        statuses = {}
        for label, response in {
            "200 state": client.get(base),
            "200 export zip": client.get(f"{base}/export"),
            "404 project": client.get(f"/api/workshop/projects/{MISSING}"),
            "404 repair": client.post(f"/api/workshop/repairs/{MISSING}/accept", json={}),
            "409 reimport": client.get(f"/api/workshop/projects/{legacy}/files"),
            "409 immutable": client.post(f"{base}/workspace", content=archive_bytes(files), headers=ZIP),
            "422 validation": client.get(f"{base}/repairs?status=not-a-status"),
            "403 csrf": plain.post(f"{base}/repairs/generate"),
        }.items():
            assert_secure_headers(response)
            statuses[label] = response.status_code
        assert statuses == {
            "200 state": 200, "200 export zip": 200, "404 project": 404, "404 repair": 404, "409 reimport": 409,
            "409 immutable": 409, "422 validation": 422, "403 csrf": 403,
        }
        assert client.get(f"{base}/export").headers["content-type"] == "application/zip"

        monkeypatch.setattr(settings, "deployment_mode", "public")
        monkeypatch.setattr(settings, "session_secret", SecretStr("s" * 40))
        monkeypatch.setattr(settings, "public_uploads_enabled", None)
        forbidden = client.post("/api/workshop/workspace?name=h", content=archive_bytes(files), headers=ZIP)
        assert forbidden.status_code == 403
        assert_secure_headers(forbidden)
        monkeypatch.setattr(settings, "deployment_mode", "local")

        monkeypatch.setattr(settings, "max_archive_files", 1)
        too_many = client.post("/api/workshop/workspace?name=h", content=archive_bytes({"a.py": b"a\n", "b.py": b"b\n"}), headers=ZIP)
        assert too_many.status_code == 413
        assert_secure_headers(too_many)

        monkeypatch.setattr(settings, "max_request_bytes", 10)
        oversized = client.post("/api/workshop/workspace?name=h", content=archive_bytes(files), headers=ZIP)
        assert oversized.status_code == 413
        assert_secure_headers(oversized)


# --- (4) Static scan: Workshop code never executes or imports anything dynamically ------------------

SCAN_GLOBS = [
    "workspace.py", "repairs/*.py", "export.py", "demo_workshop.py", "routers/workshop*.py", "sessions.py", "ownership.py",
]
BANNED_BUILTINS = {"exec", "eval", "compile", "__import__"}
BANNED_MODULES = {"importlib", "subprocess", "runpy"}
BANNED_DOTTED = {"os.system", "os.popen", "pickle.loads"}


def _scan_files() -> list[Path]:
    files = sorted({p for pattern in SCAN_GLOBS for p in APP.glob(pattern)})
    assert len(files) >= 10, files
    return files


def _dotted(node: ast.AST, aliases: dict[str, str]) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    root = aliases.get(node.id, node.id)
    return ".".join([root, *reversed(parts)])


def forbidden_calls(source: str) -> list[tuple[int, str]]:
    tree = ast.parse(source)
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                aliases[(item.asname or item.name).split(".")[0]] = item.name if item.asname else item.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for item in node.names:
                aliases[item.asname or item.name] = f"{node.module}.{item.name}"
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func, aliases)
        if name is None:
            continue
        if name in BANNED_BUILTINS or name in BANNED_DOTTED or name.split(".")[0] in BANNED_MODULES:
            hits.append((node.lineno, name))
    return hits


def test_scanner_detects_every_banned_call_form():
    source = (
        "import importlib, subprocess as sp, os\nfrom runpy import run_path\nfrom os import system\nimport pickle\n"
        "exec('a'); eval('a'); compile('a', 'f', 'exec'); __import__('os'); importlib.import_module('x')\n"
        "sp.run(['x']); os.system('x'); os.popen('x'); pickle.loads(b''); run_path('x'); system('x')\n"
    )
    assert {name for _, name in forbidden_calls(source)} == {
        "exec", "eval", "compile", "__import__", "importlib.import_module", "subprocess.run", "os.system",
        "os.popen", "pickle.loads", "runpy.run_path",
    }
    assert forbidden_calls("import re\nre.compile('x')\nast_parse = 1\n") == []


@pytest.mark.parametrize("path", _scan_files(), ids=lambda p: p.relative_to(APP).as_posix())
def test_workshop_code_has_no_dynamic_execution(path):
    assert forbidden_calls(path.read_text(encoding="utf-8")) == []


# --- (5) Additional requirement 10 tests ------------------------------------------------------------

def test_workshop_reimport_required_on_every_project_route():
    """10.3: a project without stored source answers 409 reimport_required on each workspace route."""
    with TestClient(app) as client:
        legacy = storage.create_project("legacy", analyze({"a.py": b"x = 1\n"}))["id"]
        base = f"/api/workshop/projects/{legacy}"
        calls = [
            ("GET", base), ("POST", f"{base}/repairs/generate"), ("GET", f"{base}/repairs"),
            ("POST", f"{base}/repairs/regenerate-stale"), ("GET", f"{base}/files"), ("GET", f"{base}/files/a.py"),
            ("GET", f"{base}/export"), ("POST", f"{base}/reanalyze"),
        ]
        for method, url in calls:
            response = client.request(method, url)
            assert (response.status_code, response.json().get("code")) == (409, "reimport_required"), (method, url, response.text)


def _zip_with(count: int, size: int = 10) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for i in range(count):
            archive.writestr(f"f{i}.py", "#" * size + "\n")
    return buffer.getvalue()


@pytest.mark.parametrize("route", [
    "/api/projects?name=x",
    "/api/workshop/workspace?name=x",
])
def test_archive_limit_codes_on_every_upload_route(monkeypatch, route):
    """10.24 on the upload routes that accept a body (the version route is covered in test_archive_names.py)."""
    with TestClient(app) as client:
        monkeypatch.setattr(settings, "max_archive_files", 2)
        response = client.post(route, content=_zip_with(3), headers=ZIP)
        assert (response.status_code, response.json()["code"]) == (413, "archive_too_many_files")
        monkeypatch.setattr(settings, "max_archive_files", 1000)
        monkeypatch.setattr(settings, "max_uncompressed_bytes", 50)
        response = client.post(route, content=_zip_with(1, 5000), headers=ZIP)
        assert (response.status_code, response.json()["code"]) == (413, "archive_uncompressed_too_large")
    assert storage.list_projects() == []
    assert not Path(settings.workspace_dir).exists() or not any(Path(settings.workspace_dir).iterdir())
