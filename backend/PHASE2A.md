# Phase 2A backend

Implemented by Codex for Phase 2A. Phase 1 Kiro specifications remain historical Phase 1 documents.

## API

- `POST /api/projects?name=MyProject` accepts raw ZIP bytes with `Content-Type: application/zip`; returns project ID, name, and creation time.
- `GET /api/projects` lists stored project metadata.
- `GET /api/projects/{id}/analysis` returns project metadata and its stored analysis snapshot.
- `DELETE /api/projects/{id}` removes a project and its analysis.
- `GET /api/demo/analysis` analyzes the bundled intentionally flawed project without saving it.

ZIP intake is controlled by `MAX_ARCHIVE_FILES`, `MAX_COMPRESSED_BYTES`, and `MAX_UNCOMPRESSED_BYTES` in the backend environment. Only Python source and recognized text metadata are accepted. Members are validated and read in memory; they are never extracted or executed. `DATABASE_PATH` sets the SQLite file location.

## Score

The health score is `sum(component_score × configured_weight) / sum(configured_weight of available components)`. Each component is 0–100. Unavailable components are `null`, listed in `unavailable_metrics`, and excluded before weights are normalized. The API returns configured and normalized weights.

| Component | Weight | Measured static signal |
| --- | ---: | --- |
| Syntax | 25% | Parseable Python files / Python files; unavailable with no Python files |
| Code quality | 25% | Functions at most 50 physical lines / functions; unavailable with no parseable functions |
| Complexity | 20% | Functions with estimated cyclomatic complexity at most 10 / functions; unavailable with no parseable functions |
| Documentation | 15% | (README present + documented classes/functions) / (1 + classes/functions) |
| Dependency hygiene | 10% | Dependency manifest presence only |
| Test presence | 5% | Test filename presence only |

Complexity is a basic AST branch count, not a runtime measure. `lines_of_code` counts nonblank, noncomment physical lines. Dependency vulnerabilities, test coverage, and test results are unmeasured and reported as such. Manifest or test presence alone does not verify dependency safety or test effectiveness.
