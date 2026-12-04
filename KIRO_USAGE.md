# KIRO_USAGE.md: Kiro Usage Record

This file records how Kiro was used on CodeNecromancer. It covers Phase 1 (scaffold) and Phase 4A (Resurrection Workshop). Every claim points to a path in this repository. Features that were not used are labelled as such.

## 1. Scope and honesty statement

- Kiro IDE was used, with its agent subagents (`feature-requirements-first-workflow`, `spec-task-execution`), together with the developer's own review and decisions. Kiro was not the only tool. Windows PowerShell, Python, Node.js, Vite, pytest, Hypothesis and Ollama were also used.
- Ollama is used only by the pre-existing Phase 3 planner (`backend/app/planner.py`, `backend/app/providers.py`). Phase 4A has no AI-generated repairs.
- No model names, credit figures or timings are recorded here, because they are not stored in the repository.
- Phase 4A milestone 7 (AI-generated repairs, `ai_repairs.py`) was deliberately skipped. See `.kiro/specs/resurrection-workshop/tasks.md` (task 7, unchecked) and `.kiro/steering/product-vision.md`.

## 2. Kiro capabilities overview

| Capability | Status | Evidence |
|---|---|---|
| Spec-driven development, requirements-first workflow, Phase 1 | Used | `.kiro/specs/code-necromancer-phase1/{requirements,design,tasks}.md`, `.config.kiro` (`workflowType: requirements-first`) |
| Spec-driven development, requirements-first workflow, Phase 4A | Used | `.kiro/specs/resurrection-workshop/{requirements,design,tasks}.md`, `.config.kiro` (`workflowType: requirements-first`). Requirements: 14 requirements. Design: Correctness Properties P1 to P14. Tasks: 8 milestones, `tasks.meta.json` |
| Steering documents | Used | Six files under `.kiro/steering/`: `product-vision.md`, `tech-stack.md`, `project-structure.md`, `coding-standards.md`, `security.md`, `testing.md`. Created in Phase 1, updated at the end of Phase 4A (task 8.7) |
| Spec task execution via `spec-task-execution` subagents | Used | Phase 1: one agent, sequential. Phase 4A: sequential subagents and, for milestones 4 to 6 and 8, parallel subagents with strict file ownership (wave ordering in `.kiro/specs/resurrection-workshop/tasks.md`, "Task Dependency Graph" and Notes) |
| Agent hooks | Used | Three hooks in `.kiro/hooks/`, v1 JSON format. Outcomes in section 6 |
| Correctness properties and property-based testing | Used | P1 to P14 in `.kiro/specs/resurrection-workshop/design.md`. Hypothesis tests listed in section 7 |
| Developer review gates (requirements, design, tasks) | Used | Section 4 |
| Baseline and checkpoint commits | Used | `git log --oneline`: `043f322`, `f20ecfe`, `e88c602`, `1c1dcba` |
| MCP servers | Not used | No MCP configuration exists in the repository |
| Kiro powers | Not used | No evidence in the repository |
| Autopilot-specific features | Not used | No evidence in the repository |
| Legacy `.kiro.hook` hook format | Not used | `.kiro/hooks/` contains only `*.json` |
| Milestone 7, AI-generated repairs | Not implemented | Skipped on purpose; Property 11 has no test |

## 3. Phase 1 (scaffold)

Feature name `code-necromancer-phase1`. The details below are carried over from the Phase 1 record of this file and checked against `.kiro/specs/code-necromancer-phase1/`.

- **Requirements:** 12 requirements (repository hygiene, environment variables, backend initialization, frontend initialization, frontend-to-backend communication, layout and navigation, landing page, dashboard shell, Kiro spec and steering documents, security baseline, build verification, Phase 1 scope constraint). Generated with the `feature-requirements-first-workflow` subagent. The developer reviewed and corrected them iteratively.
- **Design:** generated with the same subagent. Python 3.15 compatibility was researched (installed: Python 3.15.2, Node.js 26.13.1). The earlier record states the developer gave 8 targeted corrections applied without full regeneration. Key decisions: pydantic-settings JSON array parsing for `CORS_ORIGINS`, `apiFetch` with an AbortController timeout, a CSP compatible with Tailwind.
- **Tasks:** generated with the same subagent and corrected by the developer before approval. `tasks.md` holds a dependency-wave graph. The three optional property tests (4.3 to 4.5, marked `*`) were left unchecked and deferred.
- **Implementation:** one orchestrating agent ran the mandatory tasks sequentially through `spec-task-execution` subagents. Commit `043f322` (`feat: Phase 1 scaffold`).
- **Steering:** the six steering files were created in Phase 1 (task 11).

## 4. Phase 4A (Resurrection Workshop): spec process and review rounds

Spec location: `.kiro/specs/resurrection-workshop/`. Recorded review and correction rounds (each is a developer review of a Kiro-generated document, followed by edits):

| Round | What it changed | Where recorded |
|---|---|---|
| Requirements amendments (ten rounds, as reported by the developer) | Requirements grew to 14 requirements covering sessions, quotas, crash recovery and Git baseline | `requirements.md` (Requirements 1 to 14). The individual rounds are not itemised in the repository |
| Design corrections | Codebase findings that differ from assumptions in the requirements | `design.md`, section "Codebase Findings" |
| Tasks corrections | Recursive hook matchers (8.5), nested-file trigger (8.9), lock and lease sub-task 2.14, wave ordering | `tasks.md` task text marked "Correction:" and Notes, "Implementation corrections recorded after approval" |
| Post-M2 decisions | Upload route `POST /api/workshop/workspace?name=`; 409 `source_immutable` for existing projects; reimport always creates a new project; expiry from `last_activity_at`; archive limit codes `archive_too_many_files` and `archive_uncompressed_too_large` | `tasks.md`, Notes, "Approved decisions after Milestone 2" |
| Pre-M3 corrections (task 2.15) | Implements the archive limit codes and public-mode startup validation | `tasks.md` task 2.15 |

## 5. Phase 4A timeline by milestone

| Milestone | Produced | Checkpoint result recorded |
|---|---|---|
| M1 baseline | Regression run and Git hygiene before changes; `.gitignore` rules; commit `f20ecfe` (`chore: Phase 4A baseline`) | 56 tests passed; frontend build exit 0; lint exit 0 (`.kiro/specs/resurrection-workshop/baseline-results.md`) |
| M2 secure workspaces | Settings, anonymous sessions, CSRF, ownership, quotas, workspaces, leases (`backend/app/{config,sessions,ownership,workspace}.py`); commit `e88c602` includes M3 | 254 passed, 2 skipped |
| M3 deterministic engine | Granular rule ids, `backend/app/repairs/` (models, deterministic, engine, validator, whitespace); commit `e88c602` (`feat: secure workspaces and deterministic resurrection engine`) | 475 passed, 2 skipped |
| M4 apply, rollback, recovery | Fencing, journal, atomic apply, rollback by `apply_seq`, reconciliation | Included in the M6 checkpoint |
| M5 frontend | Workshop page, diff viewer, `backend/app/repairs/diff.py` | Included in the M6 checkpoint |
| M6 verified export | Reanalysis, resurrection progress, deterministic ZIP export; commit `1c1dcba` (`feat: repair application, workshop UI and verified export`) | 573 passed, 2 skipped; frontend build and lint exit 0 |
| M7 | Skipped | Not applicable |
| M8 demo, hooks, docs, deployment | Guided demo (`backend/app/demo_workshop.py`), security tests, steering updates, hooks, README, `docs/DEPLOYMENT.md`, `Dockerfile`, `render.yaml`, this file | Final counts: Backend: 648 passed, 2 skipped, 0 failed (pytest -q on Windows, Python 3.15.2, 1819.93 s, exit code 0; the 2 skips are symlink tests that need a privilege this account lacks); frontend `npm run build` and `npm run lint` exit 0 |

Parallel subagents were used for milestones 4 to 6 and 8, with each task owning distinct files. Tasks that edit the same file were serialised in the wave ordering (`tasks.md`, Notes).

## 6. Hooks

Three hooks exist in `.kiro/hooks/`, in the v1 standalone JSON format (`{"version": "v1", "hooks": [...]}`, PascalCase trigger names, `matcher` as a regex tested against the file path). All three use the `PostFileSave` trigger and agent actions.

| File | Purpose |
|---|---|
| `.kiro/hooks/focused-tests-on-repair-change.json` | Run a fast focused test subset after saving workspace, export, demo, repairs (nested included) or repairs tests |
| `.kiro/hooks/security-review-on-sensitive-change.json` | Review the change against `.kiro/steering/security.md` |
| `.kiro/hooks/api-docs-check-on-router-change.json` | Check README, `docs/DEPLOYMENT.md` and the design API table after a router or `main.py` change |

Source of truth for outcomes: `.kiro/specs/resurrection-workshop/hook-verification.md`. Format source: the official Kiro hook documentation, as recorded there. The legacy `*.kiro.hook` format was not used or tested.

Observed results, quoted from that file:

> | 1 | about 19:52 | `backend/app/export.py` | focused-tests | fired | HOOK_INSTRUCTION block for focused-tests appeared after the append, with `hook_event_name: PostFileSave` and this file's path. The security hook also fired, as the file is in its list. |
> | 2 | about 19:55 | `backend/app/repairs/deterministic.py` (nested) | focused-tests and security | fired (both) | Two HOOK_INSTRUCTION blocks, one for each hook, with this nested path. |
> | 3 | about 19:57 | `backend/app/workspace.py` | security | fired | The security block appeared. The focused-tests block also appeared, as expected from its pattern. |
> | 4 | about 19:58 | `backend/app/routers/workshop_verify.py` | api-docs | fired | One API docs block appeared, and none of the other hooks fired. |

Nested-file result (quoted): "`backend/app/repairs/deterministic.py` fired both the focused-tests hook and the security hook. The recursive pattern `repairs[\\/](.*[\\/])?[^\\/]+\.py$` works for a file directly under `repairs/`. A file two levels deep (for example `repairs/sub/x.py`) was not tested, since no such file exists."

Limitations (quoted): "'Fired' means the HOOK_INSTRUCTION block appeared on the result of an agent-tool file write. This shows that the PostFileSave event is delivered for agent writes. It does not prove that a manual save in the editor fires the hooks, although the docs say the same trigger covers that case."

Other recorded facts from that file:

- The hooks fired in the same session in which they were created, although the creation tool said they would be active on the next session start.
- After attempt 1 the fast subset ran once: 181 passed, 1 failed. The failure was `test_workshop_workspace.py::test_project_delete_removes_workspace_directory_in_both_modes[public]`, a 403 `uploads_disabled`. The file attributes it most likely to concurrent edits by other agents.
- The security-review and API-docs prompts were not applied as full reviews, because each test edit was a reverted comment line. Every edited file was restored byte-identical (SHA-256 checked).

Manual verification in Kiro (from the same file): open the Kiro explorer view and expand the Agent Hooks section. Confirm the three hooks are listed and enabled. Open `backend/app/export.py` in the editor, add a blank comment line and press Ctrl+S, then check the chat for the hook's prompt. Undo the edit and save again. Repeat with `backend/app/repairs/deterministic.py` and `backend/app/routers/workshop_verify.py`.

## 7. Correctness properties and property-based testing

Properties P1 to P14 are defined in `.kiro/specs/resurrection-workshop/design.md`, "Correctness Properties". P11 (AI patch validation parity) has no test because milestone 7 was skipped. The others are tested with Hypothesis and tagged with `# Feature: resurrection-workshop, Property N`.

| Property | Test file | Hypothesis examples |
|---|---|---|
| P1, P3, P4, P5 | `backend/tests/test_workshop_properties_apply.py` | 100 (`PBT` settings) |
| P2 path confinement | `backend/tests/test_workshop_paths.py` | 300 |
| P6, P12 rollback | `backend/tests/test_workshop_rollback.py` | 100 (imports `PBT` from the apply test file) |
| P7, P8 | `backend/tests/test_workshop_export_reanalysis.py` | 100 each |
| P9 session isolation | `backend/tests/test_workshop_sessions.py` | enumerated cases over every id route plus a stateful test at 100 |
| P10 crash-safe apply | `backend/tests/test_workshop_recovery.py` | 100 |
| P13 reconciliation | `backend/tests/test_workshop_fencing.py` | 100 |
| P14 whitespace | `backend/tests/test_repairs_whitespace.py` | 300 |

Other Hypothesis tests: `test_workshop_quotas.py` (accounting, 100), `test_repairs_validator.py` (100), `test_repairs_deterministic.py` (100), `test_rules_and_progress.py` (100), `test_analysis_rules.py` (100), `test_archive_names.py` (200).

## 8. Defects found and corrected during development

Each item was checked against the current code or tests.

| Defect | Found by | Fix location |
|---|---|---|
| A growth reservation on another session's workspace was charged to the caller instead of the workspace owner | Hypothesis accounting test `test_accounting_matches_live_reservations` (`backend/tests/test_workshop_quotas.py`) at the M2 checkpoint | `backend/app/sessions.py`, `reserve`: "charge the OWNER, not the caller" |
| `resolve_path` raised a raw `OSError` for Windows-invalid filename characters (WinError 123) | Property 2 test `test_property_path_confinement` (`backend/tests/test_workshop_paths.py`; its fragments include `*`, `?`, `<`, `>`, `\|`) | `backend/app/workspace.py`, `resolve_path`: `except (OSError, ValueError)` raises the generic invalid-path error |
| Test strategy produced empty candidate bytes in the corruption test | Hypothesis in `backend/tests/test_repairs_validator.py` | `test_corruption_that_changes_ast_fails` filters candidates with `if c.new_bytes` and uses `assume` |
| Route additions could silently bypass isolation checks | Design of `test_every_id_route_is_enumerated` in `backend/tests/test_workshop_sessions.py`, which fails when a new identifier route is not added to `ID_ROUTES` | Test enforces the lists; not a production fix |
| Ambient environment variables changed `Settings` results | The rule is recorded in `.kiro/steering/testing.md` ("Hermetic environment"); `backend/tests/test_workshop_config.py` clears all `NECROMANCER_*` variables in an autouse fixture | Test fixtures |

Developer-reported items that could not be confirmed from repository files and are therefore not listed as findings: the Phase 1 `focusRingColor` TypeScript build error, the diff endpoint splicing insertion repairs (the current `backend/app/repairs/diff.py` diffs two full file texts), the older test broken by the public-mode upload gate, and the P7/P8 example-count audit (the current tests use 100 examples).

## 9. What the spec-driven workflow changed

Corrections that appear in the specs before or alongside implementation:

- **Session bootstrap and CSRF:** the session cookie is issued by `GET /api/session`, and POST, PUT, PATCH and DELETE then require the CSRF header. See `.kiro/steering/security.md`, "Sessions and CSRF", and `design.md`, `sessions.py` interface.
- **Rollback order:** the `repairs.apply_seq` column is a per-workspace counter assigned under the lease, so rollback order does not depend on timestamps (`design.md`, "Additive SQLite schema"; Property 6).
- **Fencing and leases:** a lock covering the whole mutation, a lease epoch and a journal. Sub-task 2.14 was added so lock and lease infrastructure exists before any mutating endpoint (`tasks.md`, Notes, "Implementation corrections recorded after approval"). Property 10 and Property 13 formalise it.
- **Additive database changes only:** Workshop data goes in new tables, and the `projects` table is not altered (`design.md`, "Additive SQLite schema"). The ruleset version is added to snapshots without bumping `schema_version` (`design.md`, "Codebase Findings", item 2).
- **Health Score kept separate from Resurrection Progress:** requirement 6 criterion 15 and requirement 8 criterion 21 require distinct labels and a separate top-level response key.
- **Single worker:** public mode refuses to start with more than one worker, because rate limits and locks live in process memory (Notes, "Implementation corrections recorded after approval").
- **Degraded workspaces cannot export** the recovered repository (409 `workspace_degraded`, same Notes section).

## 10. Repository evidence index

| Item | Path |
|---|---|
| Phase 1 spec | `.kiro/specs/code-necromancer-phase1/` |
| Phase 4A spec | `.kiro/specs/resurrection-workshop/` (`requirements.md`, `design.md`, `tasks.md`, `tasks.meta.json`) |
| Baseline results | `.kiro/specs/resurrection-workshop/baseline-results.md` |
| Hook verification | `.kiro/specs/resurrection-workshop/hook-verification.md` |
| Hooks | `.kiro/hooks/*.json` |
| Steering | `.kiro/steering/*.md` |
| Tests | `backend/tests/` |
| Deployment | `docs/DEPLOYMENT.md`, `Dockerfile`, `render.yaml` |
| Commits | `043f322`, `f20ecfe`, `e88c602`, `1c1dcba` |

## 11. How to reproduce and verify

From the repository root (Windows PowerShell):

```
backend\.venv\Scripts\python.exe -m pytest backend/tests/ -v
```

The full suite takes about 30 minutes because of the Hypothesis tests. Slow files can be run one at a time; see `.kiro/steering/testing.md`. Frontend:

```
cd frontend
npm.cmd run lint
npm.cmd run build
```

Git state: `git log --oneline` and `git check-ignore -v .kiro/` (no output expected, so `.kiro/` is tracked).

## 12. Limitations

- The Workshop UI was verified by build and lint only. No automated browser test was run.
- The Linux runtime and the Docker image build are unverified.
- The test suite was run on Windows only.
- Milestone 7 (AI-generated repairs) is not implemented, and Property 11 has no test.
- Hook firing was verified from the agent environment (agent-tool file writes). A manual editor save was not observed; see the manual steps in section 6.
- The ten requirements amendment rounds are reported by the developer and are not itemised in the repository.
