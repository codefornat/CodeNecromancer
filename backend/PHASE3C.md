# Phase 3C Verified Resurrection

Implemented by Codex: additive repository version relationships, immutable comparison metadata, deterministic comparisons, privacy-filtered report downloads, the Verified Resurrection interface, an original/recovered demo pair, and focused unit/API tests. Existing Kiro documents, recovery records, analysis fields, and project API contracts are preserved.

## API

- `POST /api/projects/{id}/versions?name=Recovered` accepts raw `application/zip` bytes through the existing bounded secure ZIP validator. The parent must have Phase 3C metadata. Returns the new project metadata with `parent_id` and `root_id`.
- `GET /api/projects/{id}/versions` returns the version family and chronological snapshot metadata.
- `GET /api/projects/{original_id}/comparisons/{recovered_id}` compares saved snapshots in the same family, including a snapshot against itself. Unrelated families return 409. Missing snapshots return 404.
- `GET /api/projects/{original_id}/comparisons/{recovered_id}/report?format=json` downloads privacy-filtered JSON. `format=markdown` downloads Markdown.
- `POST /api/demo/resurrection` securely validates, analyzes, stores, links, and compares both bundled demo versions. Each invocation adds a new demo family visible in project history.

## Persistence and matching

Each new analysis stores SHA-256 hashes of exact imported file bytes and explicit schema, analysis, scoring, finding-matching, and hash method identifiers. The additive `repository_versions` SQLite table links child snapshots to their parent and root family. Source contents are never retained. No existing analysis is overwritten or backfilled. Deleting a project preserves surviving versions and clears their deleted-parent link.

Finding identities use rule, file path, and a hashed qualified lexical symbol path with an occurrence index. Line shifts and changing numerical complexity messages do not break matches. Repeated findings use queue-based multiset matching rather than set deduplication. Identical repeated definitions match in occurrence order; semantic identity across arbitrary code moves is not claimed.

The engine reports resolved, persistent, new, and unverifiable findings. A finding lost because the recovered file cannot parse is unverifiable. Findings exposed only after correcting an original syntax error are also marked unverifiable for newness. Removed files are identified separately from findings no longer reported in retained files. Renamed files and changed symbol identities appear as removal/addition; repository-relative paths should be consistent across uploads.

## Comparability

Overall score differences require equal analysis/scoring methods, score formula, configured weights, and applicable normalized weights. Category differences require the same scoring method and available values in both snapshots. Other metric differences require compatible analysis methods. File differences require compatible SHA-256 hashes; cycle differences require compatible architecture versions. Unavailable or incompatible values have `delta: null`, a reason, and explicit availability flags.

Snapshots lacking Phase 3C hashes or stable finding metadata require reimport. Older records remain usable by the existing autopsy, recovery, and architecture features according to their stored metadata. Stored source is unavailable for automatic reanalysis.

## Reports and scope

Downloads replace paths with consistent file aliases and omit repository names, symbol names, source, content hashes, and original free-text findings. Generic static-rule remediation accompanies finding evidence. Private alias-to-path mappings are not exported. Reports include scores, compatibility flags, metric changes, findings, file changes, and observed cycle groups.

Verification covers measured static differences only. Runtime correctness, successful repairs, executed tests, coverage, dependency safety, and checklist completion are not inferred. Syntax errors can hide static measurements. Lower counts can result from deleted code rather than repaired behavior.

The bundled recovered demo corrects syntax, documents definitions and repository usage, replaces a branch-heavy function with a lookup table, breaks an import cycle, and adds a test file. Both versions are analyzed by the actual engine. Backend pytest configuration excludes demo repositories from executable test discovery.

## Changed files

- Backend: [analysis.py](app/analysis.py), [comparison.py](app/comparison.py), [storage.py](app/storage.py), [projects.py](app/routers/projects.py), [resurrection.py](app/routers/resurrection.py), [resurrection_reports.py](app/resurrection_reports.py), [main.py](app/main.py).
- Tests: [test_resurrection.py](tests/test_resurrection.py), [pytest.ini](pytest.ini).
- Demo inputs: [original/](demo/resurrection/original/), [recovered/](demo/resurrection/recovered/).
- Frontend: [VerifiedResurrectionPage.tsx](../frontend/src/pages/VerifiedResurrectionPage.tsx), [resurrection.css](../frontend/src/resurrection.css), [client.ts](../frontend/src/api/client.ts), [UploadPanel.tsx](../frontend/src/components/analysis/UploadPanel.tsx), [App.tsx](../frontend/src/App.tsx), [Sidebar.tsx](../frontend/src/components/layout/Sidebar.tsx), [LandingPage.tsx](../frontend/src/pages/LandingPage.tsx).
- Documentation: this Phase 3C implementation record.

## Verification

All 56 backend tests passed, including discovery from the backend root with demo inputs excluded. Frontend production build and lint passed with zero lint warnings. Browser checks passed for the one-click demo, saved snapshot comparison, identical-snapshot state, finding tabs, JSON/Markdown downloads, export privacy, and legacy reimport messaging. The live demo measured health 63.75 to 100, syntax errors 1 to 0, maximum function complexity 12 to 2, and cycle groups 1 to 0. These values were computed by the analysis engine. The existing Starlette/httpx deprecation warning remains.
