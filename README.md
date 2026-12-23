# base-repo-structure

Starter template: **FastAPI** backend (Python, `uv`, Granian, NestJS-style feature modules, dishka DI, Pydantic v2, loguru) and a **Next.js** frontend (oxlint, oxfmt, Vitest). Linting, types, size limits and the NestJS-style structure are enforced in the CLI, in VS Code's Problems panel and by a pre-commit hook. The TypeScript-backend twin is `base-repo-ts` (NestJS).

Both apps start bare — add folders and libraries as features need them.

## What's enforced

- **Size** — files ≤ 500 lines (every line counted), functions ≤ 100 code lines, lines ≤ 100 characters (backend; oxfmt wraps the frontend at 100)
- **Backend structure** (tach, import-linter and the pylint plugins in `backend/tests/`, so errors show in the editor; verified with 113 + 75 rule breaks):
  - imports go routers → services → repositories — nothing skipped, nothing upward, also inside functions and under `if TYPE_CHECKING:`
  - another feature only through its services (only `*Service` classes leave `services/`) or schemas
  - features never import each other in a loop (Nest rejects module cycles without `forwardRef()`)
  - services and repositories are built only in the feature's `dependencies.py` — never in a route or through `Depends()` (dishka wires them; tests may build them)
  - `constants/` and `utils/` stay inside their feature; `utils/` can't reach services or repositories
  - FastAPI/Starlette only in routers, `dependencies.py`, `main.py`, `app_module.py`, `core/`, `common/` — never in services, repositories, schemas, constants or utils
  - every feature has the same folders, identical layer rules and its own tests; no stray files; no comments or dynamic imports that switch a check off
- **Code** — strict types (BasedPyright `recommended`, `tsc` strict); Pydantic v2 API only; schemas reject unknown fields; list endpoints return `Page[T]`; UUIDv7 ids; any warning fails the tests
- **Not caught by a tool** — which layer code belongs in when imports are allowed; provider scope choices (`Scope.APP` vs `Scope.REQUEST`); non-`*Service`/`*Repository` helper classes built directly outside `dependencies.py`; `sys.modules[...]` lookups; route permissions (auth not built yet)

## Quick start

```bash
cd backend && uv sync && cp .env.example .env
uv run granian --interface asgi --reload src.app.main:app   # http://localhost:8000/docs

cd ../frontend && nvm install && nvm use && pnpm install
pnpm run dev                                 # http://localhost:3000
```

Once per clone:

```bash
git config core.hooksPath .githooks   # pre-commit hook: runs the checks below (except build and audits), blocks failing commits
```

In VS Code: install the recommended extensions (Pylance, ESLint and the old `gauge.tach` not wanted), then **Python: Select Interpreter → `backend/.venv`** and, with a `.tsx` file open, **TypeScript: Select TypeScript Version → Use Workspace Version** (Next.js plugin). Problems then show Ruff, BasedPyright, Flake8 (function length), Pylint (size, API rules, layout), tach (structure), oxc, TypeScript and Next.js rules — details in [`SETUP.md`](SETUP.md). After files change outside the editor, run **Tach: Restart Server** (tach doesn't watch the disk).

## Checks

```bash
# backend/
uv run ruff check src tests          # lint (incl. banned imports, no blanket noqa)
uv run ruff format --check src tests # format
uv run basedpyright                  # types, import cycles
uv run flake8 src tests              # functions <= 100 code lines
uv run pylint src tests              # files <= 500 lines; services/repositories built only in dependencies.py
uv run tach check                    # layers: routers -> services -> repositories, constants/, utils/
uv run tach check-external           # declared dependencies; FastAPI only in routers
uv run lint-imports                  # no import loops between features
uv run pytest                        # tests + feature layout (folders, layer rules, tests, bypasses)
uv run pip-audit                     # dependency vulnerabilities

# frontend/
pnpm run lint          # oxlint (type-aware, size limits)
pnpm run typecheck     # next typegen && tsc --noEmit
pnpm run format:check  # oxfmt
pnpm run test          # Vitest
pnpm run build         # Turbopack
pnpm run audit         # dependency vulnerabilities
```

In VS Code: **Tasks: Run Task → `check: all`** runs the lint, typecheck, format, and test checks (excludes audits and `next build`) and lists every file's problems in the Problems panel.

## Building an app from this template

1. Follow [`SETUP.md`](SETUP.md) once: newest compatible versions, extensions, editor check.
2. Go through the [ask-first list](SETUP.md#application-specific-setup--ask-the-user-first) — server, health checks, error contract, database, Redis, auth, background jobs, events, gRPC, agent framework, frontend API types (Hey API), Docker, observability — and add only what the app needs. The database, Redis and cache patterns are written out and verified in `SETUP.md`.
3. New feature: copy `features/items/` (layer rules included), rename its modules and classes, register its router in `main.py` and its provider in `app_module.py`, add `tests/features/<name>/` — steps in [`backend/CLAUDE.md`](backend/CLAUDE.md). Never edit one feature's `tach.domain.toml`.
4. Choose libraries and optimizations from live research, not memory (`backend/CLAUDE.md` → Performance).

No CI is set up: the pre-commit hook is the gate (`git commit --no-verify` skips it).

## Layout

```
backend/src/app/
  main.py               # app factory: logger, routers, dishka (Nest main.ts)
  app_module.py         # root module (Nest AppModule): every feature's provider
  core/                 # config, logger (+ database, redis) — never imports a feature
  common/               # shared by 2+ features: schemas.py (BaseSchema, Page[T]) — never imports a feature
  features/<name>/      # routers/ · services/ · repositories/ · schemas/ · constants/ · utils/ · dependencies.py · tach.domain.toml
backend/tests/          # pylint_*.py (pylint plugins that enforce the rules) + features/<name>/ (behaviour tests, required for every feature)
frontend/src/app/       # Next.js App Router
```

The structure rules and what enforces each one are in [`backend/CLAUDE.md`](backend/CLAUDE.md#nestjs-style-structure-enforced--the-linters-fail-on-violations).

## Docs

- [`SETUP.md`](SETUP.md) — tooling setup, verification and the ask-first list (read this first)
- [`CLAUDE.md`](CLAUDE.md) — shared coding rules for AI agents, incl. the checks to run after every change
- [`AGENTS.md`](AGENTS.md) — points agents that read `AGENTS.md` (Codex, Cursor, …) to `CLAUDE.md`
- [`backend/CLAUDE.md`](backend/CLAUDE.md) — backend rules
- [`frontend/CLAUDE.md`](frontend/CLAUDE.md) — frontend rules
