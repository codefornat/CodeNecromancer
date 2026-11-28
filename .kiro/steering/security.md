# Security Constraints

## Immutable rules (all phases)

1. **No code execution from imported repositories.** Never call `exec()`, `eval()`, `subprocess`, or `importlib` on user-supplied code.
2. **No secrets in version control.** All credentials and API keys must be supplied via environment variables documented in `.env.example` files.
3. **Path traversal prevention.** All file paths from user input must be validated against an allowed base directory (future phases).

## HTTP Security Headers

The backend sets these headers on every response:

```
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
```

Rationale for CSP relaxations:
- `style-src 'unsafe-inline'` — required for Tailwind CSS utility classes
- `font-src 'self'` — allows locally bundled `@fontsource` fonts
- `img-src data:` — allows inline SVG icons as data URIs
- `connect-src 'self'` — allows `fetch()` to the same origin; update to include backend host in production

For production static file serving, configure the same headers in Nginx/Caddy (see README.md).

## CORS

Development: `http://localhost:5173` only.
Production: Set `CORS_ORIGINS` as a JSON array in the backend `.env` file:
```
CORS_ORIGINS=["https://app.example.com"]
```
pydantic-settings parses JSON arrays automatically for `list[str]` fields.

## Dependency management

- Pin all backend dependencies to exact versions in `requirements.txt`
- Review `pip audit` output before each phase release
