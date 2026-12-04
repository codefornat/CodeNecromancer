# Product Vision

## Purpose

CodeNecromancer is a platform for diagnosing, understanding and modernizing abandoned Python codebases. The tagline is **"Bringing Dead Code Back to Life."**

## Phase Roadmap

| Phase | Scope | Status |
|---|---|---|
| Phase 1 | Foundation: FastAPI backend, React frontend, health endpoint, responsive layout | Implemented |
| Phase 2 | Repository import, static analysis (AST), Health Score, dashboard | Implemented |
| Phase 3 | Resurrection Planner (deterministic fallback, optional Ollama), Software DNA, Verified Resurrection comparison and reports | Implemented |
| Phase 4A | Resurrection Workshop: deterministic repairs, diff review, accept/reject/rollback, reanalysis, ZIP export, guided demo, session isolation, deployment config | Implemented, except Milestone 7 |
| Phase 4A, Milestone 7 | Optional AI-generated repairs (`ai_repairs.py`, redaction, loopback-only client) | **Skipped, not implemented** |

## Current Scope: Not Implemented

- AI-generated repairs (Milestone 7)
- Running or testing repaired code (all verification is static)
- Automatic regeneration of stale repairs (an explicit `regenerate-stale` endpoint exists; nothing triggers it automatically)
- Authentication beyond anonymous sessions
- Persistent hosted storage (the Render free tier disk is ephemeral)

## Design Identity

Premium developer-tool aesthetic with a subtle Halloween theme. Dark backgrounds, purple accent, clean typography. No excessive gradients, animations, or decorative clutter.

## Honesty Rule

The UI and documentation report only computed values. Where a result is static-only or unverified, say so.
