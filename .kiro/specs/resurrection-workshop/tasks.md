# Implementation Plan: Resurrection Workshop (Phase 4A)

## Overview

Eight milestones, each independently verifiable and ending with a checkpoint sub-task that names concrete commands and expected results. Milestone dependencies: M1 → M2 → M3 → M4 → M5; M6 depends on M4 (its frontend sub-task 6.4 also needs the M5 page shell); M7 depends on M3 and M4 and may be skipped without blocking M8; M8 depends on M6 and M5. The deterministic end-to-end flow (M1 to M6) is finished and verified before any AI work (M7).

Commands assume Windows PowerShell from the repository root. Backend: `backend\.venv\Scripts\python.exe -m pytest backend/tests -q`. Frontend (run in `frontend`): `npm.cmd run build` and `npm.cmd run lint`.

## Tasks

- [x] 1. M1: Git baseline and regression verification
  - [x] 1.1 Inspect repository state and record the pre-change regression results
    - Run `git status`, `git status --short --untracked-files=all` and `git ls-files` before staging anything. List staged, unstaged and untracked paths.
    - Run `backend\.venv\Scripts\python.exe -m pytest backend/tests -q`, then `npm.cmd run build` and `npm.cmd run lint` in `frontend`.
    - Record the actual pass/fail counts and exit codes in `.kiro/specs/resurrection-workshop/baseline-results.md`. Paste real output only. If anything fails, record the failure as is and stop to ask the user.
    - _Requirements: 14.2, 12.1, 12.5_
  - [x] 1.2 Update `.gitignore` and `backend/.env.example` for Phase 4A
    - Exclude `.env` and `.env.*` (keep `!.env.example`), `*.pem`, `*.key`, `credentials*`, `secrets*`, `*.db`, `*.sqlite*`, `backend/data/`, `backend/data/workspaces/`, `.venv/`, `venv/`, `node_modules/`, `__pycache__/`, `.pytest_cache/`, `dist/`, pytest output files, uploaded repositories and exported archives (`*.zip` under data paths).
    - Do not exclude `.kiro/` or any path under it.
    - Verify with `git check-ignore -v backend/data/projects.sqlite3 backend/data/workspaces/x backend/.venv`, which must print a rule for each, and `git check-ignore -v .kiro/specs/resurrection-workshop/tasks.md`, which must print nothing.
    - _Requirements: 2.13, 2.27, 14.3, 1.3_
  - [x] 1.3 Create the single baseline commit
    - Run `git ls-files` and confirm no environment file other than `.env.example`, no database file, no virtual environment and no `node_modules` content is tracked. If one is tracked, stop and ask the user. Do not untrack or delete anything without approval.
    - Stage named paths only (no `git add -A`). Do not stage `_secA.md` or `_secB.md`.
    - Create exactly one commit with `git commit -m "chore: Phase 4A baseline"`. Never run `git reset`, `git commit --amend` or `git push --force`.
    - _Requirements: 14.1, 14.4, 14.5, 14.6, 14.7, 1.3_
  - [x] 1.4 Checkpoint - M1 verification
    - Run `git status` (expect a clean tree apart from the stray files named in Notes), `git log --oneline -n 3` (expect exactly one new baseline commit), `git ls-files .kiro` (expect spec and steering files listed) and `git ls-files | Select-String -Pattern "\.sqlite|\.venv|node_modules|\.env$"` (expect no output).
    - Re-run backend tests, `npm.cmd run build` and `npm.cmd run lint`, and confirm results match `baseline-results.md`. Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 14.7, 12.1_

- [x] 2. M2: Session isolation and secure workspace management (depends on M1)
  - [x] 2.1 Add configuration and environment variables
    - Edit `backend/app/config.py` and `backend/.env.example`. Add `deployment_mode` (`local` default, `public`; any other value stops startup), `session_secret`, `workspace_dir` (default `backend/data/workspaces`), per-workspace max bytes (50 MiB) and files (2000), global storage limit (1 GiB), max workspaces (100), max request bytes (50 MiB), workspace TTL (24 h public, disabled local), lease timeout (60 s), max path length (240), per-session quotas (5 projects, 3 workspaces, 100 MiB), rate limits (10 uploads, 20 AI, 10 exports per hour), allowed origins.
    - Document every variable with an inline comment in `.env.example`.
    - _Requirements: 2.6, 2.11, 2.12, 2.15, 2.17, 2.19, 2.21, 4.16, 13.12, 13.14, 13.16_
  - [x] 2.2 Add additive Workshop and session tables
    - Edit `backend/app/storage.py` `_connect()` to add `CREATE TABLE IF NOT EXISTS` for `sessions`, `ownership`, `workspaces`, `reservations`, `workspace_locks`, `repairs`, `operation_journal` and `ai_validation_failures` exactly as in the design. Alter no existing table.
    - Add storage helpers for ownership get/set and for filtering lists by owner.
    - _Requirements: 2.10, 12.2, 13.3, 13.4_
  - [x] 2.3 Implement `backend/app/sessions.py`
    - `bootstrap_session`, `require_session`, `derive_csrf_token` (HMAC-SHA256 of the session token hash under `NECROMANCER_SESSION_SECRET`), `verify_csrf` (X-Requested-With, X-CSRF-Token constant-time compare, Origin allow-list), `isolation_healthy`, in-memory `enforce_rate_limit` per session with `Retry-After`.
    - Session token from `secrets.token_urlsafe(32)`, stored only as SHA-256. Cookie is HttpOnly, SameSite=Lax, `Secure` over HTTPS.
    - Add `GET /api/session` returning `{csrf_token, isolation_healthy, deployment_mode}`.
    - _Requirements: 13.1, 13.2, 13.3, 13.10, 13.11, 13.16, 13.17, 13.18, 13.19, 13.21_
  - [x] 2.4 Wire middleware and startup checks in `backend/app/main.py`
    - Set `CORSMiddleware(allow_credentials=True)` with the explicit origin list. Add a request body size middleware (413 before reading the rest). Apply CSRF verification to POST, PUT, PATCH and DELETE. Keep the existing CSP and security headers.
    - Refuse to start when `WEB_CONCURRENCY` or `NECROMANCER_WORKERS` is above 1 in public mode, and log a warning in local mode.
    - Correction: the single-worker startup check is mandatory in public mode. Detect more than one worker from `WEB_CONCURRENCY`, `NECROMANCER_WORKERS` and a `--workers` value in the process arguments, and refuse to start unless shared locking and shared rate limiting are implemented (they are not in Phase 4A, so refusal is unconditional). Add a startup test for each detection source.
    - _Requirements: 2.19, 2.20, 11.9, 13.10, 13.11, 13.23, 13.24_
  - [x] 2.5 Implement `backend/app/ownership.py` and apply it to every existing and new endpoint
    - `require_owned_project`, `owned_project_ids`, owner lookup helpers. In public mode legacy records (no owner) return 404. In local mode they are allowed.
    - Replace `require_project` with the ownership dependency in `routers/projects.py`, `routers/recovery.py` and `routers/resurrection.py` (project list, get, analysis, architecture, delete, versions, comparisons, comparison reports, recovery plans and progress, AI availability where it depends on a record). Filter every list response by owner. Record the owner on project, version, recovery plan and comparison creation.
    - Cross-session and non-existent records return the same 404 body. Success responses stay unchanged.
    - _Requirements: 13.4, 13.5, 13.6, 13.7, 13.8, 13.9, 12.3_
  - [x] 2.6 Extend archive name validation in `backend/app/archive.py`
    - Reject with 400 (`invalid_name`, `name_collision`, `path_too_long`): case-folded duplicates, segments ending in dot or space, reserved device names with or without extension, any colon, 8.3 `~digits` forms, `\\?\` prefix, backslash, absolute paths and `..`. Keep the existing symlink, device and size checks.
    - _Requirements: 11.2, 11.3, 11.18, 11.19, 11.20_
  - [x] 2.7 Implement `backend/app/workspace.py` storage, confinement and cleanup
    - `create_workspace` stores the validated files under `original/` and copies to `working/`. It verifies the stored paths and SHA-256 values equal the project's `snapshot.file_hashes` before creating the working copy (409 `source_integrity_error`), and records `source_manifest_sha256`.
    - `resolve_path` validates UUIDs, joins under `working/`, rejects escapes using normcase-resolved comparison, and rejects reparse points (`FILE_ATTRIBUTE_REPARSE_POINT`) and symlinks on every component. Add `read_working_file`, `atomic_write` (temp file, `fsync`, `os.replace` with retry), `delete_workspace` (no link following, `PermissionError` retry, `pending_deletion` on persistent failure) and `run_cleanup_pass` (logs id, outcome and bytes only).
    - Wire a lifespan task in `main.py` that runs cleanup at startup and every 15 minutes, and lazily on access to an expired workspace (404).
    - Correction: cleanup and expiry deletion must run while holding the workspace lock from 2.14 for the whole deletion, so a cleanup pass cannot race an in-flight mutation. A workspace whose lock is busy is skipped and retried on the next pass.
    - _Requirements: 2.1, 2.2, 2.4, 2.5, 2.21, 2.22, 2.23, 2.24, 2.25, 2.26, 2.28, 2.31, 11.1, 11.17_
  - [x] 2.8 Implement atomic quotas in `backend/app/sessions.py`
    - `reserve` (single `BEGIN IMMEDIATE` transaction covering per-workspace, global, workspace-count and per-session limits) and `release(reservation_id, committed)` in a `finally`. Remove stale reservation rows at startup.
    - Error codes: 413 `archive_too_large`, 413 `global_storage_exceeded`, 503 `workspace_capacity_reached`, 429 `session_quota_exceeded`.
    - _Requirements: 2.6, 2.7, 2.15, 2.16, 2.17, 2.18, 2.32, 2.33, 13.14, 13.15, 13.25_
  - [x] 2.9 Add the Workshop router skeleton in `backend/app/routers/workshop.py`
    - Endpoints: `GET /api/workshop/projects/{id}` (state or 409 `reimport_required`), `POST .../workspace` (upload, reuses `read_repository_upload`, creates a new project and workspace, 409 `source_immutable` for an existing project id), `GET .../files`, `GET .../files/{path}`. Register the router in `main.py`.
    - In public mode with `isolation_healthy` false return 503 `isolation_unavailable` for upload, workspace and AI endpoints. Call `workspace.delete_workspace` from the existing project delete route.
    - Do not attach source to pre-Phase 4A projects. A reimport always creates a new project.
    - _Requirements: 2.8, 2.9, 2.14, 2.29, 2.30, 13.13, 13.22, 12.3_
  - [x] 2.10 Write Property 2 test: path confinement
    - File `backend/tests/test_workshop_paths.py`. Hypothesis (at least 100 examples) over hostile paths: `..`, absolute, drive letters, backslashes, NUL, UNC, `\\?\`, junction and symlink components. `resolve_path` returns a path inside `working/` or raises.
    - **Property 2: Path confinement**
    - **Validates: Requirements 2.4, 11.1, 11.3**
  - [x] 2.11 Write session isolation and CSRF tests
    - File `backend/tests/test_workshop_sessions.py`. **Property 9: Session isolation** over every existing and Workshop endpoint (parametrised): session B gets 404 with a body identical to a non-existent record, and lists never contain A's records. Legacy records are 404 in public mode and visible in local mode.
    - Cookie attributes (HttpOnly, SameSite=Lax, Secure over HTTPS). CSRF: `GET /api/session` creates a session, a reload returns the same token, another session's token yields 403 `csrf_failed`, safe methods need no token. Public mode with unhealthy isolation returns 503 on upload, workspace and AI endpoints and serves only the in-memory demo analysis. Worker count above 1 stops public-mode startup.
    - **Property 9: Session isolation**
    - **Validates: Requirements 13.5, 13.6, 13.8, 13.10, 13.11, 13.18, 13.19, 13.22, 13.23, 10.9, 10.18**
  - [x] 2.12 Write quota, lifecycle, source and Windows tests
    - File `backend/tests/test_workshop_workspace.py`. Cover: global storage limit, max workspaces, request body limit, TTL expiry and cleanup (including lazy cleanup and `pending_deletion` retry), concurrent upload and reserve threads where committed plus reserved bytes never exceed any limit and failed requests release reservations, `source_immutable`, `source_integrity_error`, legacy project returns `reimport_required`, reimport creates a new project.
    - Windows cases: junctions via `mklink /J` (skip only if creation is unavailable), reparse points, case-insensitive collisions, trailing dots and spaces, reserved device names, alternate data streams, 8.3 names, `\\?\` prefix, archives over `read_archive` limits.
    - _Requirements: 10.4, 10.10, 10.19, 10.20, 10.22, 2.7, 2.16, 2.18, 2.20, 2.23, 2.25, 2.29, 2.31_
  - [x] 2.13 Checkpoint - M2 verification
    - Run `backend\.venv\Scripts\python.exe -m pytest backend/tests -q`. Expect exit 0 with all pre-existing tests plus `test_workshop_paths.py`, `test_workshop_sessions.py` and `test_workshop_workspace.py` passing. Record the actual counts.
    - Run `git check-ignore -v backend/data/workspaces` (expect a rule) and `git ls-files backend/data` (expect no output).
    - Start the app with `backend\.venv\Scripts\python.exe -c "import app.main"` from `backend` and expect no error. Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 12.1, 10.5_
  - [x] 2.14 Minimal workspace lock and lease infrastructure
    - Added after approval so that no mutating endpoint exists before locking does. Implement in `backend/app/workspace.py`: in-process per-workspace lock, DB lease row in `workspace_locks` with `lease_epoch` fencing, `acquire_lease` (5 s wait then 409 `workspace_busy`), `release_lease` on every exit path including exceptions, and an epoch re-check helper (409 `lease_lost`). Provide a single context manager that wraps an entire mutation.
    - The lock must be held for the whole mutation: reconciliation, cleanup, backup, journal, file replacement and the DB commit. Releasing it after only the file write is a defect.
    - Task 4.1 extends this with heartbeat, lease takeover and the journal-aware reconciliation hook. Task 2.14 must be complete before any endpoint that mutates workspace state is exposed (3.7 generate and regenerate-stale, and all of M4).
    - Add tests in `backend/tests/test_workshop_workspace.py`: lock released after an exception, second acquirer gets `workspace_busy`, stale epoch gets `lease_lost`.
    - Scheduling note: 2.14 edits `workspace.py` only and runs in wave 9 next to 2.9, so it finishes before the 2.13 checkpoint (wave 11) and before M3.
    - _Requirements: 4.14, 4.15, 4.16, 4.36, 4.37_
  - [x] 2.15 Pre-M3 corrections (public-mode startup validation and archive limit codes)
    - Startup validation: in the `main.py` lifespan (reading `config.py`), in public mode refuse to start with a clear, secret-free message when `NECROMANCER_SESSION_SECRET` is missing or under 32 bytes, CORS origins are empty or contain `*`, the database is unreachable, or more than one worker is configured (keep the existing worker check). In local mode log a warning for each. Add tests for every condition in both modes, including that the message contains no secret value.
    - Archive limit codes: in `archive.py`, `read_archive` file-count and uncompressed-size violations raise errors that map to HTTP 413 with `archive_too_many_files` and `archive_uncompressed_too_large` (not `archive_too_large`, which stays the per-workspace quota code). Map them wherever `UnsafeArchive` is handled: `routers/projects.py`, `routers/workshop.py`, `routers/resurrection.py`. Other archive errors keep HTTP 400. Add tests per route.
    - Frontend: in `frontend/src/api/client.ts` and the upload call sites, show specific user-readable messages for `archive_too_many_files`, `archive_uncompressed_too_large`, `archive_too_large`, `isolation_unavailable`, `csrf_failed`, `session_quota_exceeded`, `global_storage_exceeded`, `workspace_capacity_reached` and `request_too_large`. Run `npm.cmd run build` and `npm.cmd run lint`.
    - Re-run the full M2 regression and the 2.13 checkpoint criteria (`pytest backend/tests -q`, `git check-ignore -v backend/data/workspaces`, `git ls-files backend/data`, `import app.main`) and record actual counts.
    - _Requirements: 13.26, 11.21, 10.23, 10.24, 13.23, 13.12_

- [x] 3. M3: Deterministic repair generation and validation (depends on M2)
  - [x] 3.1 Add granular rule ids, ruleset version and new rules to `backend/app/analysis.py`
    - Set `rule_id` to the granular id table in the design while keeping `category`, `WEIGHTS`, score components and `score.formula` unchanged. Add `RULESET_VERSION = 2`, `RULE_ALIASES` and `NEW_IN_V2`, and record `snapshot.ruleset_version`.
    - Add rules `docstring.missing_module`, `import.unused`, `format.trailing_whitespace` and `format.missing_final_newline`. They add to `findings` only and must not touch any score counter.
    - _Requirements: 3.23, 3.24, 3.25, 3.26, 3.28, 3.29, 3.35, 3.37_
  - [x] 3.2 Add the alias layer and Resurrection Progress to `backend/app/comparison.py`
    - When snapshot `ruleset_version` values differ, match on `(file, RULE_ALIASES.get(rule_id, rule_id), symbol_id)`, remove `NEW_IN_V2` findings from both sides and list them in `findings.non_comparable_rules`. Same-version comparisons stay unchanged.
    - Add `resurrection_progress(findings)` per the design formula (`not_applicable` when resolved plus persistent is 0). Expose it only as a separate top-level key when requested. Never alter `score`.
    - _Requirements: 3.27, 3.36, 6.10, 6.11, 6.12, 6.13, 6.14, 6.15, 12.8_
  - [x] 3.3 Create `backend/app/repairs/models.py` and repair persistence helpers
    - Pydantic models `Repair`, `RepairStatus`, `BehaviourImpact`, with the fields in the design (including `base_sha256`, `post_sha256`, `apply_seq`, `documentation_stub`, `ai_generated`, `runtime_verification='not_verified'`). Add repair row helpers in `storage.py` or `repairs/`.
    - _Requirements: 3.2, 3.16, 3.17, 3.18, 3.39, 4.3_
  - [x] 3.4 Implement docstring, final newline and unused import generators in `backend/app/repairs/deterministic.py`
    - `find_candidates(path, source, findings)` offers a repair only for a genuine finding. Decode with `tokenize.detect_encoding`, require a byte-exact re-encode round trip, skip files with undecodable bytes or a lone `\r`.
    - Docstring stubs `"""TODO: document <name>(<params>)."""` built from the signature only, `documentation_stub=1`. No repair if the body starts on the header line. Final newline uses the file's own terminator. Unused-import removal is `potentially_changing` with risk of at least `medium`.
    - Output is deterministic and ordered.
    - _Requirements: 3.3, 3.12, 3.13, 3.30, 3.38, 3.39, 3.44, 3.45, 3.46_
  - [x] 3.5 Implement token-aware trailing whitespace in `backend/app/repairs/deterministic.py`
    - Use `tokenize.generate_tokens` to find lines whose terminator lies inside a `STRING` token or an `FSTRING_START` to `FSTRING_END` span (Python 3.12+). Strip only outside those lines, strip comments, leave backslash-continuation lines unchanged. A tokenize error yields no repair. Preserve BOM, encoding and per-line terminators.
    - _Requirements: 3.42, 3.44, 3.45_
  - [x] 3.6 Implement `backend/app/repairs/validator.py`
    - `validate_syntax` (`ast.parse`), `validate_structural` by repair kind: docstring-only (AST equal after stripping docstrings), unused import (original tree minus exactly the declared import), whitespace and newline (`ast.dump` equality including string values). Reject added top-level side effects and undeclared name or import removal. Handle `import a, b, c` removing a single name.
    - _Requirements: 3.7, 3.21, 3.22, 3.43, 3.15_
  - [x] 3.7 Implement `backend/app/repairs/engine.py` generation and stale regeneration, plus endpoints
    - `generate_repairs(workspace_id, use_ai=False)` analyses the working copy and stores only validated candidates. `regenerate_stale` creates new rows against the current base hash and leaves superseded rows `stale`. Add `POST .../repairs/generate`, `GET .../repairs` and `POST .../repairs/regenerate-stale` to `routers/workshop.py` with ownership and the lock-busy error path.
    - Set risk `high` for control-flow or signature changes. Bulk-accept helpers must exclude `potentially_changing` and `high` risk repairs.
    - Correction: generate and regenerate-stale mutate workspace state, so each must run inside the 2.14 lock context manager for the whole operation. Do not expose these endpoints until 2.14 is complete. Add a test that a concurrent second call gets 409 `workspace_busy` and that the lock is released after a failure.
    - _Requirements: 3.1, 3.2, 3.4, 3.9, 3.10, 3.14, 4.22, 4.23, 4.24_
  - [x] 3.8 Write whitespace repair tests including Property 14
    - File `backend/tests/test_repairs_whitespace.py`. Hypothesis (at least 100 examples) over lines mixing string tokens, triple-quoted strings, f-strings, comments, backslash continuations, LF, CRLF and mixed endings, BOM and encodings: the repair is discarded or its `ast.dump` equals the original, string interiors are unchanged and encoding and terminators are preserved.
    - Example tests: PEP 263 cookies, undecodable files, lone `\r`, header-line bodies.
    - **Property 14: Whitespace repair preserves the AST and string literals**
    - **Validates: Requirements 3.42, 3.43, 3.44, 3.45, 3.46, 10.17**
  - [x] 3.9 Write rule, alias and progress tests
    - File `backend/tests/test_rules_and_progress.py`. Assert new rules do not change `score.value` for repositories lacking the condition, a snapshot with ruleset 1 compared with a ruleset 2 snapshot of the same files gives the same resolved, persistent and new sets as a same-version comparison, new-only rules appear in `non_comparable_rules`, `score.available` stays true, and Resurrection Progress for zero original findings, all resolved, none resolved, new findings, file removal and unverifiable findings.
    - _Requirements: 3.27, 3.29, 3.36, 3.37, 6.11, 6.12, 10.14, 10.21_
  - [x] 3.10 Write repair engine tests
    - File `backend/tests/test_repairs_engine.py`. Cover deterministic ordering on repeated runs, no repair without a finding, `behaviour_impact` and risk assignment, bulk exclusion, validator pass and fail cases per repair kind, unused-import edge cases, stale regeneration (new ids, superseded rows stay `stale`), and API tests for generate, list and regenerate (success, `reimport_required`, ownership 404).
    - _Requirements: 3.12, 3.13, 3.14, 3.30, 4.22, 4.23, 4.24, 10.3, 10.10_
  - [x] 3.11 Checkpoint - M3 verification
    - Run `backend\.venv\Scripts\python.exe -m pytest backend/tests -q`. Expect exit 0, including the original tests and the new M3 tests. Record actual counts.
    - Run `backend\.venv\Scripts\python.exe -c "from app.analysis import analyze, RULESET_VERSION; print(RULESET_VERSION)"` from `backend` and expect `2`. Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 10.5, 3.37_

- [x] 4. M4: Repair application, rollback and crash recovery (depends on M3)
  - [x] 4.1 Implement the workspace lock, lease epoch and fencing in `backend/app/workspace.py`
    - `acquire_lease` (in-process lock plus DB lease, `BEGIN IMMEDIATE`, increments `lease_epoch`, 5 s wait then 409 `workspace_busy`, 60 s lease with heartbeat every 15 s), `release_lease` on every exit path, epoch re-check helper (409 `lease_lost`). Takeover of an expired lease runs `reconcile_workspace` first.
    - Correction: this task extends the minimal infrastructure from 2.14 (heartbeat, takeover with reconciliation, fencing on every write and commit) rather than creating it. Every mutating operation (apply, rollback, reject, regenerate, reconciliation, cleanup) holds the lock for its entire duration, including reconciliation, cleanup and file replacement, not only the file write.
    - _Requirements: 4.14, 4.15, 4.16, 4.17, 4.36, 4.37_
  - [x] 4.2 Implement backups, journal and `apply_seq` in `backend/app/workspace.py`
    - `write_backup` (exact bytes, `fsync`, hash verified), `begin_journal`, `mark_file_replaced`, `commit_journal` (same DB transaction as the repair status change), `next_apply_seq` (monotonic, under the lease), Windows `os.replace` retry with backoff. Reserve size delta plus backup bytes before writing (413 `workspace_quota_exceeded`).
    - _Requirements: 4.13, 4.18, 4.19, 4.26, 4.29, 4.32, 4.33, 2.33_
  - [x] 4.3 Implement reconciliation and startup recovery in `backend/app/workspace.py`
    - `reconcile_workspace` follows the design decision table (roll forward when the file equals the post-hash, abort when it equals the pre-hash, quarantine and set `degraded` for any other hash). It is idempotent. `recover_interrupted_operations` runs in the `main.py` lifespan before the first request and on every lease acquisition. Mutating calls on a degraded workspace return 409 `workspace_degraded`.
    - Correction: `reconcile_workspace` must run inside the workspace lock for its whole duration, including quarantine and the status update, whether it is called at startup, on lease takeover or on demand. A startup pass that cannot acquire a workspace lock skips it and marks it for retry. Add a test that reconciliation does not run while another holder has the lock.
    - _Requirements: 4.21, 4.34, 4.35_
  - [x] 4.4 Implement accept, reject and rollback in `backend/app/repairs/engine.py`
    - `accept_repair` order: lease, hash check against `base_sha256` (stale 409), `confirm_behaviour_impact` check (422 `confirmation_required`), syntax and structural validation (422 `validation_failed`), backup, journal, temp write, `os.replace`, DB commit. `reject_repair` changes no file. `rollback_repair` checks dependents by `apply_seq` (409 `dependent_repairs` in reverse order) and the post-hash (409 `rollback_conflict`), then restores the exact backup bytes without decoding. Record UTC decision times.
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 4.12, 4.20, 4.27, 4.28, 4.30, 4.31, 3.19_
  - [x] 4.5 Add accept, reject and rollback endpoints to `backend/app/routers/workshop.py`
    - `POST /api/workshop/repairs/{id}/accept|reject|rollback` with ownership through the repair's workspace, CSRF, and the error codes in the design. Add a change-history list to the repairs response (decision, UTC timestamp).
    - _Requirements: 4.7, 4.10, 13.6, 13.10_
  - [x] 4.6 Write Property 1 test: original copy immutability
    - File `backend/tests/test_workshop_properties_apply.py`. Hypothesis (at least 100 examples) over random sequences of generate, accept, reject, rollback, regenerate: every byte under `original/` equals the imported bytes.
    - **Property 1: Original_Copy immutability**
    - **Validates: Requirements 2.2, 4.2**
  - [x] 4.7 Write Property 3, 4 and 5 tests
    - Same file. Rejection leaves `working/` byte-identical (**Property 3**). Proposals failing `ast.parse` leave the file unchanged and return a validation failure (**Property 4**). A recorded `base_sha256` differing from the current file blocks apply, marks the repair `stale` and leaves the file unchanged (**Property 5**).
    - **Property 3: Rejection leaves the Working_Copy unchanged**
    - **Property 4: Unparsable proposals never reach disk**
    - **Property 5: Stale base hash blocks application**
    - **Validates: Requirements 4.8, 4.5, 4.6, 4.3, 4.4, 4.22**
  - [x] 4.8 Write Property 6 and 12 tests
    - File `backend/tests/test_workshop_rollback.py`. Accept then roll back in reverse `apply_seq` order restores the pre-accept bytes (**Property 6**). Rollback restores exact bytes for any BOM, declared encoding and LF, CRLF or mixed endings, with equal SHA-256 (**Property 12**). Example tests for `dependent_repairs` ordering and `rollback_conflict`.
    - **Property 6: Accept/rollback round trip**
    - **Property 12: Rollback restores exact bytes**
    - **Validates: Requirements 4.9, 4.10, 4.27, 4.28, 4.29, 4.30, 4.31**
  - [x] 4.9 Write Property 10 and fault-injection tests
    - File `backend/tests/test_workshop_recovery.py`. For both apply and rollback, inject failure at four points: before `os.replace`, after `os.replace` and before the `file_replaced` update, after `file_replaced` and before the DB commit, after the DB commit. After each, run reconciliation twice and assert the file is entirely prior or entirely new and the repair status agrees with the file.
    - **Property 10: Crash-safe atomic apply**
    - **Validates: Requirements 4.13, 4.20, 4.21, 10.8, 10.15**
  - [x] 4.10 Write Property 13 and fencing tests
    - Same file or `backend/tests/test_workshop_fencing.py`. Hypothesis over file hash class (pre, post, other), journal state, DB status and run count: state after one run equals state after N runs, and a hash that is neither pre nor post is never overwritten and degrades the workspace. Fencing: a stale-epoch holder cannot write or commit (409 `lease_lost`), and takeover happens only after reconciliation.
    - **Property 13: Journal reconciliation is idempotent**
    - **Validates: Requirements 4.34, 4.35, 4.36, 4.37, 10.16**
  - [x] 4.11 Write concurrency and API tests for apply endpoints
    - File `backend/tests/test_workshop_apply_api.py`. Two threads accept repairs on one workspace: one success plus one 409 `workspace_busy`, or two serialised successes, with `working/` and DB consistent. API tests for accept, reject, rollback and regenerate-stale covering success, validation error, `confirmation_required`, `stale`, `reimport_required`, cross-session 404 and CSRF failure.
    - _Requirements: 10.3, 10.7, 3.19, 4.15_
  - [x] 4.12 Checkpoint - M4 verification
    - Run `backend\.venv\Scripts\python.exe -m pytest backend/tests -q`. Expect exit 0 with M4 tests passing (all Hypothesis tests at 100 or more examples). Record actual counts.
    - Run the recovery tests alone with `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_workshop_recovery.py backend/tests/test_workshop_fencing.py -q` and expect exit 0. Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 10.5, 10.8, 10.15, 10.16_

- [x] 5. M5: Workshop frontend and diff viewer (depends on M4)
  - [x] 5.1 Add server-side diff rows in `backend/app/repairs/diff.py` and an endpoint
    - `difflib`-based side-by-side rows `{line, kind: added|removed|unchanged, text}` for a repair. Return them in the repair response or via `GET /api/workshop/repairs/{id}/diff` in `routers/workshop.py`. Add unit tests in `backend/tests/test_repairs_diff.py`.
    - _Requirements: 7.2, 7.3_
  - [x] 5.2 Update `frontend/src/api/client.ts` for sessions, CSRF and Workshop calls
    - `apiFetch` uses `credentials: 'include'`, calls `GET /api/session` at load and after reload or a 403 `csrf_failed`, keeps the CSRF token in memory only, and sends `X-Requested-With` and `X-CSRF-Token` on non-GET requests. `uploadProject` sets `xhr.withCredentials = true` and the same headers. Existing call sites stay unchanged.
    - Add typed functions: `getWorkshopState`, `createWorkspace`, `generateRepairs`, `listRepairs`, `acceptRepair`, `rejectRepair`, `rollbackRepair`, `regenerateStaleRepairs`, `reanalyzeWorkspace`, `downloadWorkspaceExport`, `getAiStatus`, `runWorkshopDemo`, `getRepairDiff`.
    - _Requirements: 13.20, 7.1, 12.3_
  - [x] 5.3 Add the route, sidebar entry, page shell, project selector and file explorer
    - Edit `frontend/src/App.tsx` (route `workshop`) and `components/layout/Sidebar.tsx` (`NAV_ITEMS` entry). Create `pages/WorkshopPage.tsx`, `components/workshop/ProjectSelector.tsx`, `FileExplorer.tsx`, `ReimportRequiredBanner.tsx`. Keep all existing routes and sidebar entries.
    - _Requirements: 7.1, 7.2, 7.6_
  - [x] 5.4 Implement the highlighter and diff viewer
    - Create `components/workshop/pythonHighlight.ts` (hand-rolled tokenizer: keywords, strings, comments, numbers, no dependency) and `DiffViewer.tsx` (side by side, `+` and `-` markers in addition to colour).
    - _Requirements: 7.2, 7.3, 7.4, 12.4_
  - [x] 5.5 Implement repair list, badges, confirmation dialog, history and rollback controls
    - Create `RepairList.tsx` (filters by file and status, stale label with regenerate action, documentation stub label with the "docstring presence, not quality" sentence), `RiskBadge.tsx`, `ValidationBadges.tsx` (syntax, structural, runtime `not_verified`), `ConfirmBehaviourImpactDialog.tsx` (unchecked checkbox keeps accept disabled), `ChangeHistory.tsx` (UTC timestamps). Show the notice that heuristic repairs do not guarantee preserved runtime behaviour. No bulk accept for `potentially_changing` or `high` risk.
    - _Requirements: 3.10, 3.11, 3.14, 3.16, 3.20, 3.39, 4.7, 4.25, 7.2, 7.11_
  - [x] 5.6 Implement states, accessibility and responsive layout
    - Reuse `LoadingState`, `EmptyState`, `ErrorState`. Progress indicator with an accessible name, empty state with no repairs, errors shown while prior data stays visible. Keyboard operation, `aria-label` on icon-only controls, text labels for risk and status, palette tokens from `index.css`, no horizontal page scroll from 360 px to 1920 px (tab switcher below the `md:` breakpoint).
    - _Requirements: 7.5, 7.7, 7.8, 7.9, 7.10, 7.11, 7.12_
  - [x] 5.7 Checkpoint - M5 verification
    - In `frontend`: `npm.cmd run build` and `npm.cmd run lint` must both exit 0. Check the gzip size of the Workshop chunk and record it (no new runtime dependency expected: `git diff --stat frontend/package.json` shows no dependency additions).
    - Run `backend\.venv\Scripts\python.exe -m pytest backend/tests -q` and expect exit 0. Manual check by the user: keyboard-only pass over the page, 360 px and 1920 px widths. Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 12.1, 12.4, 7.4_

- [x] 6. M6: Verified Resurrection integration and repository export (depends on M4; sub-task 6.4 also needs M5)
  - [x] 6.1 Implement reanalysis in `backend/app/routers/workshop.py`
    - `POST /api/workshop/projects/{id}/reanalyze`: 409 `no_accepted_repairs` when none accepted. Otherwise read `working/` files, call `analyze()`, `storage.create_version` with the original as parent, set ownership of the new version, return `{recovered_project_id}`. Existing comparison endpoint accepts the version unchanged and can return `resurrection_progress` as a separate key.
    - _Requirements: 6.1, 6.2, 6.3, 6.5, 6.8, 6.9, 6.15, 13.4_
  - [x] 6.2 Implement `backend/app/export.py`
    - `build_zip(workspace_id)`: sorted POSIX entry names, fixed `ZipInfo` timestamp `(1980,1,1,0,0,0)`, `ZIP_DEFLATED`, working tree only, exclude `.journal/`, `original/` and any path failing confinement or link checks, no absolute, drive-letter, backslash or `..` entries. Reject over-limit workspaces with 413. Log only workspace id, entry count and bytes.
    - Correction: `build_zip` and the export endpoint refuse a workspace whose status is `degraded` (needs_attention) with 409 `workspace_degraded`. No normal recovered-repository export is produced for it. If a diagnostic export is offered, it needs an explicit request parameter, a `DIAGNOSTIC-NOT-A-RECOVERY.txt` entry and a filename that says diagnostic, and it excludes every quarantined or unreconciled file. Hold the workspace lock while the export reads the tree.
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7_
  - [x] 6.3 Add report additions and the export endpoint to `backend/app/routers/workshop.py`
    - `GET /api/workshop/projects/{id}/export` with the export rate limit. Report endpoint returns `export_report` output plus the keys `what_was_verified` and `what_was_not_verified` (literal lists from the requirements), Static_Verification labelling, the heuristic repair disclaimer and the Documentation_Stub statement. `export_report` and `compare_snapshots` signatures stay unchanged.
    - _Requirements: 5.1, 6.6, 6.7, 8.11, 8.12, 3.11, 3.39, 13.16_
  - [x] 6.4 Implement the results UI
    - Create `components/workshop/VerifiedPanel.tsx` and add reanalyse and download controls to `WorkshopPage.tsx`. Show Original and Recovered Health Score, resolved, persistent and new findings, file-level changes, and "Resurrection Progress (findings addressed)" under a distinct label with the note that it is not the Health Score. Show "What was verified" and "What was NOT verified". Values come from API responses only.
    - _Requirements: 6.4, 6.7, 6.13, 8.11, 8.12, 8.21_
  - [x] 6.5 Write Property 7 and 8 tests and integration API tests
    - File `backend/tests/test_workshop_export_reanalysis.py`. Two exports of an unchanged working tree are byte-identical with accepted content only (**Property 7**). Repeated `compare_snapshots` of a fixed pair gives identical resolved, persistent and new sets (**Property 8**). API tests: reanalyse (success, `no_accepted_repairs`, cross-session 404), report keys, export ZIP opens with `zipfile.ZipFile` and contains no unsafe entry names, export 413, log output contains no source content.
    - **Property 7: Export determinism and accepted-only content**
    - **Property 8: Comparison determinism**
    - Add tests for the degraded rule: export of a `degraded` workspace returns 409 `workspace_degraded` and no ZIP; if a diagnostic export exists, it is labelled as diagnostic and contains no quarantined or unreconciled file.
    - **Validates: Requirements 5.2, 5.4, 5.6, 5.7, 6.8, 6.9**
  - [x] 6.6 Checkpoint - M6 verification
    - Run `backend\.venv\Scripts\python.exe -m pytest backend/tests -q` (expect exit 0) and, in `frontend`, `npm.cmd run build` and `npm.cmd run lint` (expect exit 0). Record the actual results.
    - Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 12.1, 10.5_

- [ ] 7. M7: Optional Ollama-generated repairs (depends on M3 and M4; may be skipped without blocking M8)
  - [ ] 7.1 Implement the loopback-only client in `backend/app/ai_repairs.py`
    - `_is_loopback_host` (every resolved address loopback), `ai_status`, and an `httpx.Client` with `trust_env=False`, `follow_redirects=False`, connect 5 s and total 60 s timeouts, peer-address re-check after connect, response size cap 32 KiB, and any redirect marks AI unavailable for the request. Export the loopback helper for reuse by `providers.py` with only an import-level change there.
    - _Requirements: 3.5, 11.6, 11.7, 11.8, 11.11, 11.12, 11.13, 11.14_
  - [ ] 7.2 Implement redaction and prompt construction in `backend/app/ai_repairs.py`
    - `redact` (API keys, tokens, JWTs, private-key blocks, password assignments, `.env`-style assignments, tokens of 20 or more characters above 4.5 bits per character). Exclude `.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa*`, `credentials*`, `secrets*` from prompts entirely. Prompt of at most 16 KiB with source inside a delimited data block and an instruction to treat it as inert data. Response parsed with a strict (`extra="forbid"`) model.
    - _Requirements: 3.6, 11.4, 11.8, 11.15, 11.16_
  - [ ] 7.3 Implement AI repair generation and AI-specific validation
    - `generate_ai_repairs(workspace_id, findings)` in `ai_repairs.py`. Extend `repairs/validator.py` with AI rules: single file, valid UTF-8, at most 32 KiB, edits only within the finding line plus or minus 2, no new `os`, `subprocess` or `socket` import, no new `exec`, `eval`, `__import__`, network or file-write call. Every AI repair also passes the full deterministic pipeline, gets `ai_generated=1` and `behaviour_impact='potentially_changing'`, and failures increment `ai_validation_failures`. Wire `use_ai` in `repairs/engine.py`. Any AI error returns deterministic repairs only.
    - _Requirements: 3.4, 3.7, 3.8, 3.31, 3.32, 3.33, 3.34, 3.41_
  - [ ] 7.4 Add the AI status endpoint and the `use_ai` option
    - `GET /api/workshop/ai/status` returning `{available, reason}` and `use_ai` handling on `repairs/generate` in `routers/workshop.py`, with the AI rate limit and 503 `isolation_unavailable` in an unhealthy public mode. Document AI variables in `backend/.env.example`.
    - _Requirements: 3.4, 3.5, 13.16, 13.22_
  - [ ] 7.5 Add the optional AI toggle to the UI
    - In `WorkshopPage.tsx` add an AI toggle labelled "optional" and "AI-generated", an unavailable-AI informational banner (not an error) and an "AI-generated, review required" badge on AI repairs. Default is off and nothing blocks on AI.
    - _Requirements: 8.5, 8.7, 8.8, 3.41_
  - [ ] 7.6 Write loopback and redirect tests
    - File `backend/tests/test_ai_security.py`. Reject non-loopback hosts, hosts resolving to any non-loopback address, a peer-address mismatch after connect (DNS rebinding simulation) and redirects (including to non-loopback addresses). Assert `trust_env` is false and redirects are not followed.
    - _Requirements: 10.11, 11.7, 11.11, 11.12, 11.13, 11.14_
  - [ ] 7.7 Write redaction and prompt tests
    - File `backend/tests/test_ai_redaction.py`. Seeded secrets (keys, tokens, PEM blocks, password assignments, high-entropy strings) are absent from the constructed prompt, excluded files never appear, the prompt stays under 16 KiB, and prompt-injection text inside source stays inside the data block.
    - _Requirements: 10.11, 11.4, 11.8, 11.15, 11.16, 3.6_
  - [ ] 7.8 Write Property 11 and AI patch rejection tests
    - File `backend/tests/test_ai_patches.py`. Hypothesis (at least 100 examples): a patch is returned only if it passes the deterministic validator plus AI rules. Example tests for each rejection rule: malformed JSON, above 32 KiB, multiple files, edits outside the allowed line range, new `os`/`subprocess`/`socket` imports, new `exec`/`eval`/`__import__`/network/file-write calls. Each rejection increments the failure count.
    - **Property 11: AI patch validation parity**
    - **Validates: Requirements 3.31, 3.32, 3.33, 3.8, 10.11**
  - [ ] 7.9 Write graceful degradation tests
    - File `backend/tests/test_ai_degradation.py`. With Ollama stopped, timing out or returning malformed output, generation with `use_ai=true` returns deterministic repairs with HTTP 200 and AI status `unavailable`, and the accept, reanalyse and export flow still works.
    - _Requirements: 3.4, 8.5, 8.7_
  - [ ] 7.10 Checkpoint - M7 verification
    - Run `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_ai_security.py backend/tests/test_ai_redaction.py backend/tests/test_ai_patches.py backend/tests/test_ai_degradation.py -q` (expect exit 0), then the full backend suite (expect exit 0) and `npm.cmd run build` plus `npm.cmd run lint` in `frontend` (expect exit 0).
    - Run the deterministic flow tests with Ollama not running to confirm M7 did not change them. If the user skips M7, record "M7 skipped" and continue to M8. Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 10.5, 12.1, 8.7_

- [ ] 8. M8: Guided demonstration, Kiro hooks, security tests and final verification (depends on M6 and M5; independent of M7)
  - [x] 8.1 Extend the demo repository and add `backend/app/demo_workshop.py`
    - Edit files under `backend/demo/flawed_project/` (modules stay at 4 or more) so the demo has at least one function or class without a docstring (score-moving), plus an unused import (in `isolated.py`, not the syntax-broken `broken.py`), trailing whitespace in `legacy.py` and a file lacking a final newline. Use no fabricated values.
    - `ensure_demo_workspace(session_id)` copies the read-only demo into a per-session workspace through `create_workspace`. The demo source is never modified.
    - _Requirements: 8.1, 8.13, 8.14, 8.20, 13.13_
  - [x] 8.2 Add the demo endpoint and public fail-closed static demo
    - `POST /api/demo/workshop` in `routers/workshop.py` (per-session demo workspace). In public mode with unhealthy isolation, serve a read-only `analyze()` of the demo computed in memory with no session, workspace, DB row or file created.
    - _Requirements: 8.13, 13.13, 13.22_
  - [x] 8.3 Implement the guided flow UI
    - Create `components/workshop/GuidedDemoFlow.tsx` driving: analyse original, generate repairs (AI optional and labelled), review, accept selected (excluding `potentially_changing` and `high` risk from any accept-all), reanalyse, view improvement, download. State that Documentation_Stubs raise the documentation component by docstring presence only. Add a "Guided Demo" mode in `WorkshopPage.tsx`. All numbers come from API responses.
    - _Requirements: 8.2, 8.3, 8.4, 8.5, 8.7, 8.8, 8.18, 8.21_
  - [x] 8.4 Write demo verification tests
    - File `backend/tests/test_workshop_demo.py`. `test_workshop_demo_scores_match_analyze`: run the flow with deterministic repairs, recompute Original and Recovered Health Score, delta and Resurrection Progress with `analyze()` and `compare_snapshots()` on the actual workspace contents and assert equality. Assert a positive delta occurs only with at least one resolved `docstring.missing_function` or `docstring.missing_class` finding, and a zero or negative delta is reported as computed. Assert the whole flow completes with Ollama unavailable and the demo source files are unchanged.
    - _Requirements: 8.3, 8.4, 8.6, 8.7, 8.9, 8.10, 8.16, 8.17, 8.19_
  - [x] 8.5 Create the Kiro hooks
    - Create three files under `.kiro/hooks/` in the format the installed Kiro accepts (v1 JSON via the hook creation tool, or the legacy `.kiro.hook` format if v1 is rejected): focused tests on save of `backend/app/(workspace|repairs|ai_repairs|export).py`, a security review reminder on save of `backend/app/(workspace|archive|ai_repairs).py`, and an API documentation check on save of `backend/app/routers/*.py`. Record which format was accepted.
    - Correction: matchers must also cover nested files, using recursive globs such as `backend/app/repairs/**/*.py` in addition to the top-level modules (`backend/app/workspace.py`, `ai_repairs.py`, `export.py`). Apply the same recursive pattern to the security review and API documentation hooks where they cover a directory.
    - _Requirements: 9.1, 9.2, 9.3, 9.4_
  - [x] 8.6 Write remaining security and repository hygiene tests
    - File `backend/tests/test_workshop_security.py`. `git check-ignore` reports the workspace root, `backend/data/` and SQLite paths as ignored and `.kiro/` as not ignored. Logs for cleanup, export and AI contain no file content, file names or secret matches. Security response headers (CSP) are present on Workshop responses. Confirm Workshop code never imports, executes or installs workspace content (static scan of `workspace.py`, `repairs/`, `export.py` for `exec`, `eval`, `subprocess`, `importlib` use on workspace data). Add any listed test from requirement 10 still missing (check each of 10.1 to 10.22 against the test files).
    - _Requirements: 10.4, 10.12, 11.5, 11.9, 4.12, 5.7, 2.26_
  - [x] 8.7 Update steering documents
    - Edit `.kiro/steering/tech-stack.md` (new modules, no new pip packages, hand-rolled highlighter and measured gzip size), `testing.md` (Workshop test files, property tags P1 to P14, commands), `security.md` (sessions, CSRF, loopback AI rules, redaction, `resolve_path`) and `project-structure.md` (new backend modules and frontend components).
    - _Requirements: 1.2, 7.4_
  - [x] 8.8 Update README and API documentation
    - Edit `README.md`: Workshop usage, new environment variables, `uvicorn app.main:app --workers 1` requirement, local versus public mode, endpoint table from the design, honest statement of static-only verification. Do not claim anything that was not run.
    - _Requirements: 13.23, 12.5, 6.7_
  - [x] 8.9 Trigger each hook once and record the outcome
    - Save one matching file for each of the three hooks and observe whether each fired. Record "fired" or "did not fire" exactly as observed. Do not invent outcomes.
    - Correction: the focused-tests hook must also be triggered by saving a nested file under `backend/app/repairs/` (for example `backend/app/repairs/deterministic.py`), and that result is recorded separately. If the nested edit does not fire, fix the pattern and re-run.
    - _Requirements: 9.5, 9.6_
  - [x] 8.10 Update `KIRO_USAGE.md`
    - Add only Kiro features actually used in Phase 4A (spec workflow, steering, hooks that fired, subagents if used). Label any planned but unused feature as not used or omit it. Record the hook format that was accepted.
    - _Requirements: 1.4, 1.5, 9.6_
  - [-] 8.11 Checkpoint - final verification and report
    - Run `backend\.venv\Scripts\python.exe -m pytest backend/tests -q` (expect exit 0, all pre-existing and new tests, Hypothesis tests at 100 or more examples), then in `frontend` `npm.cmd run build` and `npm.cmd run lint` (expect exit 0). Run `git status` and `git check-ignore -v .kiro/` (expect no output).
    - Walk the guided demo once with Ollama stopped and confirm every step completes. Write a final report listing actual test counts, build and lint results, hook outcomes, skipped items (for example M7) and known limitations. Stop after Phase 4A. Ensure all tests pass, ask the user if questions arise.
    - _Requirements: 12.1, 12.5, 12.6, 10.5, 8.7_

## Notes

- Tasks marked with `*` are optional. This plan has none: every property test (P1 to P14) and every test listed in requirement 10 is required.
- M7 (Ollama) may be skipped entirely. M8 does not depend on it, and the guided demo must work without Ollama.
- Windows: run npm through `npm.cmd`, make sure `C:\Program Files\nodejs` is on `PATH`, and use `backend\.venv` for all Python commands.
- Never execute, import or install anything from imported repositories. Verification is static only.
- Add no paid dependency. Prefer the standard library. Any new runtime dependency needs the documented exception in `design.md`.
- Do not fabricate evidence. Record actual test output, hook outcomes and sizes. State failures as they occurred.
- The backend runs as a single worker (`--workers 1`). The in-memory rate limiter is valid only for one worker.
- Stray files `.kiro/specs/resurrection-workshop/_secA.md` and `_secB.md` are leftovers. Remove them only with explicit user approval, and do not stage them in the baseline commit.
- Stop after Phase 4A. Do not start a later phase.

### Approved decisions after Milestone 2

- New repository uploads use `POST /api/workshop/workspace?name=`.
- `POST /api/workshop/projects/{id}/workspace` for an existing project returns 409 `source_immutable`.
- A reimport always creates a new project.
- Workspace expiration is based on `last_activity_at` (plus TTL), not on the stored `expires_at`.
- Archive read-limit errors use `archive_too_many_files` and `archive_uncompressed_too_large`, because `archive_too_large` is the per-workspace quota code. Task 2.15 implements these and the public-mode startup validation.

### Implementation corrections recorded after approval

- The workspace lock covers the entire mutation (reconciliation, cleanup, backup, journal, file replacement, DB commit), and public mode refuses to start with more than one worker. Touched: 2.4, 2.7, 2.14, 4.1, 4.3.
- Recovered-repository export is blocked for `degraded` workspaces with 409 `workspace_degraded`. Any diagnostic export is labelled and excludes unreconciled files. Touched: 6.2, 6.5.
- Kiro hooks use recursive globs so nested files under `backend/app/repairs/` are matched, and verification triggers on a nested edit. Touched: 8.5, 8.9.
- Minimal lock and lease infrastructure is a new sub-task 2.14, required before any mutating endpoint (3.7 generate and regenerate-stale, and M4). Task 4.1 extends it. Touched: 2.14, 3.7, 4.1.
- Wave ordering serialises tasks that edit the same file (`workspace.py`, `routers/workshop.py`, `WorkshopPage.tsx`, `deterministic.py`, `sessions.py`). Waves for M7 are scheduled after M6 only to avoid file conflicts. Skipping M7 leaves M8 unaffected.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3"] },
    { "id": 3, "tasks": ["1.4"] },
    { "id": 4, "tasks": ["2.1", "2.2", "2.6"] },
    { "id": 5, "tasks": ["2.3"] },
    { "id": 6, "tasks": ["2.4", "2.5"] },
    { "id": 7, "tasks": ["2.8"] },
    { "id": 8, "tasks": ["2.7"] },
    { "id": 9, "tasks": ["2.9", "2.14"] },
    { "id": 10, "tasks": ["2.10", "2.11", "2.12"] },
    { "id": 11, "tasks": ["2.13"] },
    { "id": 12, "tasks": ["2.15"] },
    { "id": 13, "tasks": ["3.1"] },
    { "id": 14, "tasks": ["3.2", "3.3"] },
    { "id": 15, "tasks": ["3.4", "3.6"] },
    { "id": 16, "tasks": ["3.5"] },
    { "id": 17, "tasks": ["3.7"] },
    { "id": 18, "tasks": ["3.8", "3.9", "3.10"] },
    { "id": 19, "tasks": ["3.11"] },
    { "id": 20, "tasks": ["4.1"] },
    { "id": 21, "tasks": ["4.2"] },
    { "id": 22, "tasks": ["4.3"] },
    { "id": 23, "tasks": ["4.4"] },
    { "id": 24, "tasks": ["4.5"] },
    { "id": 25, "tasks": ["4.6", "4.7", "4.8", "4.9", "4.10", "4.11"] },
    { "id": 26, "tasks": ["4.12"] },
    { "id": 27, "tasks": ["5.1", "5.2"] },
    { "id": 28, "tasks": ["5.3", "5.4"] },
    { "id": 29, "tasks": ["5.5"] },
    { "id": 30, "tasks": ["5.6"] },
    { "id": 31, "tasks": ["5.7"] },
    { "id": 32, "tasks": ["6.1", "6.2"] },
    { "id": 33, "tasks": ["6.3"] },
    { "id": 34, "tasks": ["6.4", "6.5"] },
    { "id": 35, "tasks": ["6.6"] },
    { "id": 36, "tasks": ["7.1"] },
    { "id": 37, "tasks": ["7.2"] },
    { "id": 38, "tasks": ["7.3"] },
    { "id": 39, "tasks": ["7.4"] },
    { "id": 40, "tasks": ["7.5", "7.6", "7.7", "7.8", "7.9"] },
    { "id": 41, "tasks": ["7.10"] },
    { "id": 42, "tasks": ["8.1"] },
    { "id": 43, "tasks": ["8.2"] },
    { "id": 44, "tasks": ["8.3", "8.4"] },
    { "id": 45, "tasks": ["8.5"] },
    { "id": 46, "tasks": ["8.6", "8.7", "8.8"] },
    { "id": 47, "tasks": ["8.9"] },
    { "id": 48, "tasks": ["8.10"] },
    { "id": 49, "tasks": ["8.11"] }
  ]
}
```
