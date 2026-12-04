# Security Constraints

## Immutable rules (all phases)

1. **No code execution from imported repositories.** Never call `exec()`, `eval()`, `subprocess`, or `importlib` on user-supplied code. Repairs are produced by static rules and validated by parsing (`ast`) only. Repaired code is never run or tested.
2. **No secrets in version control.** All credentials and API keys come from environment variables documented in `.env.example`. `NECROMANCER_SESSION_SECRET` is never committed, logged or echoed.
3. **Path traversal prevention.** All file paths from user input are validated against the workspace root (see Workspace confinement).

## HTTP Security Headers

The backend sets these headers on every response:

```
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
```

Rationale for CSP relaxations:
- `style-src 'unsafe-inline'`: required for Tailwind CSS utility classes
- `font-src 'self'`: allows locally bundled `@fontsource` fonts
- `img-src data:`: allows inline SVG icons as data URIs
- `connect-src 'self'`: `fetch()` to the same origin (the Docker deployment serves SPA and API from one origin)

## CORS

Development: `http://localhost:5173` only. Production with a separate frontend origin: set `CORS_ORIGINS` as a JSON array. A wildcard origin is refused because credentials are enabled.

## Sessions and CSRF

- Anonymous sessions: `GET /api/session` issues an opaque random token in the `session` cookie (`HttpOnly`, `SameSite=Lax`, `Secure` when the request is HTTPS). Only a SHA-256 hash of the token is stored.
- CSRF: `POST`, `PUT`, `PATCH` and `DELETE` require an `X-CSRF-Token` header equal to an HMAC-SHA256 of the session hash under `NECROMANCER_SESSION_SECRET`, compared with `hmac.compare_digest`, and, when an `Origin` or `Referer` header is present, an allowed origin. Failure is `403 csrf_failed`.
- Per-session quotas (projects, workspaces, bytes) and hourly rate limits (uploads, AI, exports) return 429 or 503 with a `{detail, code}` body. Rate limits and workspace locks are in process memory, so one worker only.

## Ownership (404 policy)

Every project, workspace and repair record is tied to a session hash (`ownership.py`). A record owned by another session and a record that does not exist produce the identical `404`, so IDs cannot be probed. Records created before sessions existed (legacy) are handled by `ownership.py`; see its docstring.

## Deployment modes and fail-closed startup

- `NECROMANCER_DEPLOYMENT_MODE` is `local` (default) or `public`. Any other value stops startup.
- Public mode refuses to start when the session secret is missing or shorter than 32 bytes, when more than one worker is requested (`WEB_CONCURRENCY`, `NECROMANCER_WORKERS` or `--workers`), or when the CORS origin list is empty (a `*` origin is refused whenever credentials are enabled). Error messages never contain the secret.
- In public mode, upload, workspace and AI routes also fail closed with `503 isolation_unavailable` while isolation checks fail (for example the database is unreachable).
- Local mode logs warnings for the same problems instead of failing.
- `NECROMANCER_PUBLIC_UPLOADS_ENABLED`: unset means uploads are on in local mode and **off in public mode**. When off, routes that accept user archives (`POST /api/projects`, `POST /api/projects/{id}/versions`, `POST /api/workshop/workspace`) return `403 uploads_disabled`. The guided demo endpoints keep working.

## Workspace confinement

- Each Workshop project has a Workspace under `NECROMANCER_WORKSPACE_DIR/<id>/` with an `original` copy (never modified) and a `working` copy.
- `workspace.resolve_path` is the gate for user-supplied relative paths into `working/`. It splits and validates the path (`_split_relpath`), rejects any existing component that is a symlink or reparse point (checked with `lstat` and `FILE_ATTRIBUTE_REPARSE_POINT`), and confirms the real path stays under the working root. Failures raise one generic invalid-path error.
- `archive.py` rejects reserved Windows names and enforces the file-count, compressed-size and uncompressed-size limits on imports.
- Export reads only `working/`; `original/` and `.journal/` are excluded.

## Atomic writes, leases and recovery

- Applying or rolling back a repair writes to a temporary file in the same directory and replaces atomically, after re-checking the base content hash (stale hash blocks the change).
- Each mutation holds an in-process lock and a database lease with an epoch (fencing token). A heartbeat renews the lease; a holder that loses it aborts with `409 lease_lost`.
- A journal records each step before it happens. After a crash or lease takeover, reconciliation resolves pending entries. It is idempotent (Property 13).
- Rollback restores the exact original bytes, including encoding and line endings (Property 12).
- Per-workspace and global byte limits, file limits and a workspace TTL (86400 s default in public mode) bound storage.

## Logging

Cleanup, export and apply logs contain IDs and counts only, not file contents or file names.

## Designed but NOT implemented in this build (Milestone 7 skipped)

- AI-generated repairs (`ai_repairs.py`), including the redaction of secrets before any text reaches a model and the loopback-only Ollama client rules (loopback host check, resolved-address check, peer-address check after connect, no redirects, `trust_env` off).
- Property 11 (AI patch validation parity).

Existing Phase 3 Ollama planning sends only finding IDs and allowlisted categories and severities, never source files, and falls back to deterministic rules when Ollama is unavailable.

## Residual risks

- Lease takeover window: after a holder stalls past the lease timeout, a second holder can take over before the first notices; fencing and reconciliation limit but do not eliminate the window.
- The test suite ran on Windows only. The Linux runtime, the Docker image, HTTPS `Secure` cookie detection behind a proxy and symlink-escape handling on Linux are unverified.
- Rate limits are per process and reset on restart.
- Storage on the Render free tier is ephemeral.
- Uploads on a public host are a risk the operator accepts by enabling the flag.

## Dependency management

- Pin all backend dependencies to exact versions in `requirements.txt`.
- Review `pip audit` output before each release (not run in this environment).
