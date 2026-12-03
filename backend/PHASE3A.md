# Phase 3A Resurrection Planner

Implemented by Codex: Ollama provider boundary, typed recovery planning, deterministic fallback, SQLite plan and checklist persistence, recovery API, React planner, and focused tests. Kiro specifications remain unchanged.

## API

- `GET /api/ai/availability` checks whether the configured Ollama model is installed. This is a point-in-time status, not a guarantee that generation will succeed.
- `POST /api/projects/{id}/recovery-plan` creates and stores a new plan from an existing analysis.
- `GET /api/projects/{id}/recovery-plan` retrieves the latest plan, including saved checklist progress. Returns 404 when no plan exists.
- `POST /api/projects/{id}/recovery-plan/{plan_id}/progress` saves `{"completed_ids": ["finding-0"]}`. Unknown or duplicate recommendation IDs are rejected.

The additive `recovery_plans` table preserves existing project records and analysis contracts. Generating a new plan starts a new checklist; older plans remain stored. Deleting a project cascades to its plans. Checklist completion is self-reported and does not establish successful repairs.

## Configuration

The backend environment supports `OLLAMA_BASE_URL` (default `http://localhost:11434`), `OLLAMA_MODEL` (`qwen2.5:3b`), `OLLAMA_TIMEOUT_SECONDS` (60), `OLLAMA_CONTEXT_TOKENS` (4096), and `PLANNER_MAX_FINDINGS` (20). Use the existing local Ollama installation; the application does not install or pull models. Configure the base URL only to a trusted service.

## Recommendation grounding

Each recommendation contains its original finding, priority, explanation, suggested remediation, estimated difficulty, expected benefit, known affected files, and provenance. The provider interface supports future adapters without enabling paid services.

Ollama receives finding IDs and allowlisted categories and severities only. Source, repository names, paths, identifiers, and free-text finding descriptions never enter the prompt. The system instruction treats input as data. Typed, bounded responses must reference exactly the supplied findings with no duplicates or extra fields. Ollama can estimate priority and difficulty; explanation, remediation, and expected benefit remain grounded in deterministic analysis and category rules. The UI labels these as AI-prioritized recommendations.

Unavailable services or models, malformed responses, timeouts, and invalid finding references produce a labeled rule-based plan. AI input is bounded by the configured batch and context limits; remaining findings receive rule-based recommendations. Every genuine finding remains represented. No vulnerabilities, performance gains, or successful repairs are inferred.
