# AGENTS.md

Operating guide for coding agents in Peaky Peek (`agent_debugger`). `CLAUDE.md` is the
Claude Code counterpart of this file and also carries Claude-only hook and Playwright MCP
notes.

## Facts

- Three surfaces: `agent_debugger_sdk/` (Python SDK), `api/` (FastAPI server), `frontend/`
  (React + TypeScript + Vite). `storage/` holds the database engine and Alembic migrations,
  `collector/` event ingestion, `tests/` the Python suite.
- Use `python3`, not `python`. Python >= 3.10 (CI runs 3.10-3.12). Frontend needs Node 22
  (`frontend/.nvmrc`) and npm; CI installs with `npm ci`.
- `uv.lock` only serves the `uv run` recipes in `justfile` and `adws/`; the application install
  is pip extras from `pyproject.toml`.
- `peaky-peek` is a console script in both `pyproject.toml` (SDK CLI) and
  `pyproject-server.toml` (server CLI); which one resolves depends on install order. Start the
  server with `make server` instead.

## Setup

```bash
make install-dev              # pip install -e ".[server,langchain,pydantic-ai,crewai,dev]"
cd frontend && npm install
pre-commit install
```

## Commands (repo root unless noted)

```bash
ruff check .                                                  # Python lint (make lint)
ruff format --check .                                         # pre-commit only
python3 -m pytest -q                                          # full suite (make test)
python3 -m pytest -q tests/test_api_contract.py -k sessions   # one focused test
python3 -m pytest -q tests/e2e                                # e2e only; opt out with -m 'not e2e'
python3 scripts/hooks/check_api_contract.py                   # CI gate: API <-> frontend contract
cd frontend && npm run build                                  # tsc && vite build
cd frontend && npm run test                                   # vitest run
cd frontend && npm run lint                                   # eslint, zero warnings
make server                                                   # uvicorn api.main:app --reload on :8000
make frontend                                                 # Vite dev server on :5173
make help                                                     # all targets, including demo-*
```

CI (`.github/workflows/ci.yml`) runs on every push and PR: ruff, pytest with a 70% coverage
floor, the frontend build and tests, and the contract check, plus pip-audit, npm audit, gitleaks,
and real-service jobs (Redis buffer, framework adapters, browser smoke). `ruff format --check`
and ESLint run only through pre-commit; pyright and bandit are advisory.

## Boundaries

- API <-> frontend contract: when a payload shape changes, edit `api/schemas.py`,
  `frontend/src/types/index.ts`, and `frontend/src/api/client.ts` together;
  `scripts/hooks/check_api_contract.py` fails CI on drift.
- SDK <-> API: event capture or field changes touch `agent_debugger_sdk/core/`,
  `agent_debugger_sdk/checkpoints/`, `api/schemas.py`, and the related `api/` routes.
- Auto-instrumentation: `agent_debugger_sdk/auto_patch/`, `agent_debugger_sdk/adapters/`,
  `tests/auto_patch/`.
- Packaging: `pyproject.toml` and `pyproject-server.toml` are separate packages; inspect both.
- Schema changes are Alembic revisions in `storage/migrations/versions/`; the server prepares
  the schema at startup (`prepare_database` in `storage/engine.py`).
- Do not touch unrelated user changes in the worktree. Do not scan `.venv*`,
  `frontend/node_modules`, `frontend/dist`, `dist`, `traces/`, or cache directories unless the
  task points there; `traces/` emits permission noise in naive filesystem scans.

## Testing notes

- `asyncio_mode = "auto"`: async tests need no marker. `xfail_strict = true`: an xfail that
  passes fails the run.
- `integration` tests need API keys and are deselected by default. `e2e` tests start a real
  uvicorn subprocess on a free port with a temp SQLite database and run in the default suite.
- Tests get an isolated per-worker temp database from `tests/conftest.py`; never point them at
  a real database.

## Debug route

- Logging is stdlib `logging`. SDK and transport failures log at WARNING on the
  `agent_debugger` logger with `event_id` / `session_id`. `make server` runs uvicorn in the
  foreground and app warnings go to stderr; there is no configured formatter or log file, and
  request ids appear only in the `X-Request-ID` response header.
- `curl localhost:8000/health` reports database and Redis connectivity and the run mode.
- Focused reproduction: `python3 -m pytest -q tests/sdk/core/test_emitter.py` (asserts via `caplog`).
- In local mode the collector accepts requests only from loopback clients
  (`collector/server.py`; others get 403).

## Workflow

- Branch off `main` for non-trivial changes. Use conventional commits: `feat:`, `fix:`,
  `refactor:`, `docs:`, `test:`, `chore:`.
- Copy `.env.example` for server settings; `.env` is gitignored and never committed.
- Releases are tag-driven; see `.github/workflows/publish.yml`.
- When a command or path in this file changes, update it in the same change (and `CLAUDE.md`
  where it repeats the same fact).
