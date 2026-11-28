# Coding Standards

## TypeScript

- Strict mode enabled in `tsconfig.json` (`"strict": true`)
- No `any` without a comment explaining why
- All exported functions and components have explicit return types
- Prefer `interface` over `type` for object shapes; `type` for unions/aliases
- Use `const` over `let` where possible

## Python

- Type hints on all public functions and class attributes
- Pydantic v2 patterns only (no `class Config`, use `model_config = SettingsConfigDict(...)`)
- Use `logging` module (not `print`) for all application output
- Functions under 40 lines; modules under 200 lines
- Format and lint with Ruff (`ruff check`, `ruff format`)

## React

- Functional components only (no class components)
- One component per file
- Props interfaces defined above the component
- `useEffect` cleanup functions prevent state updates after unmount

## Git

- Commit messages follow Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`)
- Never commit `.env` or `.env.local`
- The `.kiro/` directory must always be tracked
