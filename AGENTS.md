# Repository Coding Rules

The backend follows a NestJS-style feature structure that the linters enforce (`backend/AGENTS.md` → NestJS-style structure). Backend rules live in `backend/AGENTS.md`, frontend rules in `frontend/AGENTS.md`; each loads only for sessions working in that folder.

## Repo Core Rules

1. **PERFORMANCE FIRST** — analyze complexity before coding; avoid O(n²), use dict/set lookups, batch ops
2. **MODULAR** — functions ≤100 lines, files ≤500 lines, enforced as errors by the linters. Split the code; never raise a limit, disable a rule or loosen a structure check to make a failure go away

## Run the checks after every change

You can't see VS Code's Problems panel — the CLI checks show you the same errors (`file:line: message`). After changing code, run the checks for the side you touched and fix every failure before calling the work done:

```bash
# backend/
uv run ruff check src tests          # lint, banned imports
uv run ruff format --check src tests # format
uv run basedpyright                  # types, import cycles
uv run flake8 src tests              # functions <= 100 code lines
uv run pylint src tests              # files <= 500 lines; construction, API rules, feature layout (tests/pylint_*.py)
uv run tach check                    # NestJS-style layers (backend/AGENTS.md)
uv run tach check-external           # declared dependencies; FastAPI only in routers
uv run lint-imports                  # no import loops between features
uv run pytest -q                     # behaviour tests; rules are enforced by the linters above

# frontend/
pnpm run lint && pnpm run typecheck && pnpm run format:check && pnpm run test
```

- Done only when every check passes; never commit with `--no-verify` (the pre-commit hook runs these same checks)
- A tach or pylint structure failure means the code is in the wrong place — move it; never change the rules to make it pass (`backend/AGENTS.md` → When a check fails)
