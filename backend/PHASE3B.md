# Phase 3B Software DNA

Implemented by Codex: static architecture analysis, an additive architecture API, Software DNA graph and file-tree views, a multi-module demo, and focused tests. Kiro specifications and existing recovery plans remain unchanged.

## API and persistence

`GET /api/projects/{id}/architecture` returns project identity, `available`, `architecture`, and a descriptive `message`. Unknown projects return 404. Older projects without architecture return 200 with `available: false` and `architecture: null`, explaining that reimport is required because source files are not retained.

New analyses include a versioned `architecture` object in the existing SQLite analysis JSON. No database migration or replacement of existing records is required. Existing metric, finding, score, and recovery API fields remain intact. The demo uses the existing `GET /api/demo/analysis` endpoint and computes architecture from bundled source.

## Evidence and resolution

The inventory contains imported file paths, types, byte sizes, and inferred nonempty directories. Each Python file has a path-based node ID, inferred dotted module identifier, parse status, function and class counts, total and maximum function complexity, file finding counts and severity, internal incoming/outgoing module counts, external and unresolved reference counts, isolation status, and cycle group.

Absolute imports resolve against repository modules. Package initializers and namespace packages are indexed. Relative imports resolve from the importing module's inferred package; references above that package are unresolved. Conventional `src/` roots and single archive wrappers with metadata or nonidentifier names are recognized. Ambiguous module identifiers remain unresolved. Custom import roots and Python path changes are not executed.

An AST import matching an indexed module creates an internal edge with the import line as evidence. Imported members are checked against static module declarations; unknown members and wildcard exports remain unresolved. Absolute references outside the local module index are labeled external references, with installation and runtime resolution explicitly unverified. Missing imports under a known local root are unresolved local references. Dynamic imports and dynamic exports are not inferred.

Cycle groups are strongly connected components of the confirmed internal graph, found with iterative Kosaraju traversal. Groups include self-imports. Internal incoming/outgoing counts deduplicate module relationships while retaining individual import evidence. A module is isolated only when it parses and has no incoming or outgoing internal relationships, external references, or unresolved imports. Invalid source has unavailable AST metrics and is not declared isolated.

## Interface

Software DNA provides repository and demo selection, a searchable SVG module graph, zoom, background pan, fit-to-view, internal-link and external-reference filters, severity colors, cycle highlights, a legend, file tree, summary cards, and node inspection. External references use dashed links. Unresolved imports are displayed separately without fabricated edges. Module nodes support keyboard activation. No graph dependencies were installed.

The safe demo retains its syntax error and adds an actual service/repository cycle, external `requests` reference, missing local adapter, complex function, missing docstrings, and isolated module. Imported code and demo code are parsed, never executed or installed.

## Changed files

- Backend: [architecture.py](app/architecture.py), [analysis.py](app/analysis.py), [projects.py](app/routers/projects.py), [test_architecture.py](tests/test_architecture.py).
- Demo: [README.md](demo/flawed_project/README.md), [requirements.txt](demo/flawed_project/requirements.txt), [isolated.py](demo/flawed_project/isolated.py), [package initializer](demo/flawed_project/autopsy_demo/__init__.py), [models.py](demo/flawed_project/autopsy_demo/models.py), [service.py](demo/flawed_project/autopsy_demo/service.py), [repository.py](demo/flawed_project/autopsy_demo/repository.py).
- Frontend: [SoftwareDNAPage.tsx](../frontend/src/pages/SoftwareDNAPage.tsx), [ModuleGraph.tsx](../frontend/src/components/architecture/ModuleGraph.tsx), [dna.css](../frontend/src/dna.css), [client.ts](../frontend/src/api/client.ts), [App.tsx](../frontend/src/App.tsx), [Sidebar.tsx](../frontend/src/components/layout/Sidebar.tsx), [LandingPage.tsx](../frontend/src/pages/LandingPage.tsx), [AnalysisDashboard.tsx](../frontend/src/components/analysis/AnalysisDashboard.tsx).
- Documentation: this Phase 3B implementation record.

## Verification

All 44 backend tests passed. The frontend production build and lint passed with zero lint warnings. Browser checks passed for zoom, pan, fit, internal/external filters, search, node inspection, metadata selection, and the legacy-project reimport message. The existing Starlette/httpx deprecation warning remains.
