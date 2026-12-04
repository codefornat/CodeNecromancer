# Testing Approach

## Backend (pytest + Hypothesis)

**Test location:** `backend/tests/`

**Full suite (from repo root):**
```
backend\.venv\Scripts\python.exe -m pytest backend/tests/ -v
```
The full suite takes about 30 minutes because of the Hypothesis property tests. `pytest --collect-only` currently lists 650 tests in 35 files. The final full run was 648 passed, 2 skipped, 0 failed (1819.93 s, exit code 0); the 2 skips are symlink tests that need a privilege this account lacks.

**Quick subset (no slow property files):**
```
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_health.py backend/tests/test_workshop_config.py backend/tests/test_workshop_startup.py backend/tests/test_workshop_main.py backend/tests/test_repairs_models.py backend/tests/test_repairs_diff.py -q
```

**Slow Hypothesis files, run separately** (one file per command keeps failures readable):
```
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_workshop_properties_apply.py -q
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_workshop_sessions.py -q
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_workshop_recovery.py backend/tests/test_workshop_fencing.py backend/tests/test_workshop_rollback.py -q
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_workshop_export_reanalysis.py backend/tests/test_workshop_paths.py backend/tests/test_repairs_whitespace.py -q
```
Pass an explicit shell timeout (30 minutes for the full suite).

## Test files (collected counts)

| Area | Files (count) |
|---|---|
| Phase 1-3 | `test_health` (8), `test_phase2a` (12), `test_analysis_rules` (30), `test_architecture` (9), `test_archive_names` (34), `test_recovery` (15), `test_resurrection` (12), `test_rules_and_progress` (21) |
| Repairs | `test_repairs_models` (40), `test_repairs_deterministic` (30), `test_repairs_engine` (31), `test_repairs_diff` (14), `test_repairs_validator` (26), `test_repairs_whitespace` (25) |
| Sessions and ownership | `test_sessions_unit` (8), `test_ownership` (7), `test_workshop_sessions` (38), `test_workshop_quotas` (16) |
| Workspace and apply | `test_workshop_workspace` (58), `test_workshop_paths` (12), `test_workshop_storage` (3), `test_workshop_fencing` (12), `test_workshop_recovery` (10), `test_workshop_rollback` (6), `test_workshop_apply_api` (23), `test_workshop_apply_smoke` (12), `test_workshop_properties_apply` (4), `test_workshop_router` (8) |
| App, config, delivery | `test_workshop_config` (3), `test_workshop_startup` (13), `test_workshop_main` (25), `test_static_serving` (17) |
| Export, demo | `test_workshop_export_reanalysis` (10), `test_workshop_demo` (18) |

Counts reflect the tree when this document was edited; other tasks may add files (for example `test_workshop_security.py`).

## Property tags (design.md "Correctness Properties")

Each property test carries a comment `# Feature: resurrection-workshop, Property N: <title>`.

| Property | Where |
|---|---|
| P1 Original_Copy immutability | `test_workshop_properties_apply.py` |
| P2 Path confinement | `test_workshop_paths.py` |
| P3 Rejection leaves Working_Copy unchanged | `test_workshop_properties_apply.py` |
| P4 Unparsable proposals never reach disk | `test_workshop_properties_apply.py` |
| P5 Stale base hash blocks application | `test_workshop_properties_apply.py` |
| P6 Accept/rollback round trip | `test_workshop_rollback.py` |
| P7 Export determinism, accepted-only content | `test_workshop_export_reanalysis.py` |
| P8 Comparison determinism | `test_workshop_export_reanalysis.py` |
| P9 Session isolation | `test_workshop_sessions.py` (focused cases also in `test_ownership.py`) |
| P10 Crash-safe atomic apply | `test_workshop_recovery.py` |
| P11 AI patch validation parity | **Not implemented** (Milestone 7 skipped) |
| P12 Rollback restores exact bytes | `test_workshop_rollback.py` |
| P13 Journal reconciliation idempotent | `test_workshop_fencing.py` |
| P14 Whitespace repair preserves AST and strings | `test_repairs_whitespace.py` |

Hypothesis profile: `settings.register_profile("ci", max_examples=100, suppress_health_check=[HealthCheck.too_slow])`. Individual tests may set their own `@settings`.

## Test infrastructure rules

- Backend tests use `TestClient` (requires `httpx`); no external services. `conftest.py` replaces it with a CSRF-aware client that gets a real session cookie and sends `X-CSRF-Token` and `X-Requested-With`. CSRF is never bypassed.
- **Hermetic environment:** tests must not depend on the developer's shell or `.env`. Tests that build `Settings` or exercise startup validation must clear every `NECROMANCER_*` variable (for example with `monkeypatch.delenv`) before setting what they need. A stray `NECROMANCER_DEPLOYMENT_MODE` or `NECROMANCER_SESSION_SECRET` in the environment otherwise changes results.
- Workspace and storage tests redirect `settings.workspace_dir` and `settings.database_path` to `tmp_path` with `monkeypatch.setattr`.
- Test-only routes (for exception handler testing) are added in test files only, never in production code.
- Each test class covers one concern.
- Do not mock the behaviour under test (workspace I/O, apply, rollback); tests run against real temporary directories.

## Frontend

Lint with oxlint plus TypeScript strict mode via `tsc -b`. No frontend unit tests.

```
cd frontend
npm.cmd run lint
npm.cmd run build
```
Both exited 0 in the final run (2026-12-04). The Workshop UI has not been exercised in an automated browser test; it was verified by build and lint only.

## Not tested

Linux runtime, Docker image build, HTTPS cookie flags behind a proxy, and AI repair paths (not implemented).
