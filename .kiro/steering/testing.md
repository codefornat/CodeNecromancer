# Testing Approach

## Backend (pytest + Hypothesis)

**Test location:** `backend/tests/`

**Run command (from repo root):**
```
backend\.venv\Scripts\python.exe -m pytest backend/tests/ -v
```

### Phase 1 tests

| Test | Type | File |
|---|---|---|
| `GET /api/health` → 200 + correct body | Example | `test_health.py` |
| Response time < 500 ms | Example | `test_health.py` |
| CSP header present | Example | `test_health.py` |
| `X-Content-Type-Options: nosniff` | Example | `test_health.py` |
| `X-Frame-Options: DENY` | Example | `test_health.py` |
| Global handler → 500 for non-HTTPException | Example (test-only route) | `test_health.py` |
| HTTPException (404) → not caught by global handler | Example | `test_health.py` |

### Phase 2+ property-based tests (deferred)

Hypothesis tests for Settings validation, CSP on all responses, and schema validation will be added in Phase 2 when more endpoints and configuration fields are introduced.

**Hypothesis configuration:**
```python
from hypothesis import settings, HealthCheck
settings.register_profile("ci", max_examples=100, suppress_health_check=[HealthCheck.too_slow])
settings.load_profile("ci")
```

## Frontend

**Phase 1:** ESLint + TypeScript strict mode only. No unit tests in Phase 1.

**Run lint:**
```
cd frontend && npm.cmd run lint
```

**Phase 2+:** Add Vitest for component unit tests when logic complexity justifies it.

## Test infrastructure rules

- Backend tests use `TestClient` (requires `httpx`) — no external services
- Test-only routes (for exception handler testing) are added in test files only, never in production code
- Each test class covers one concern
