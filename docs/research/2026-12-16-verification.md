# Verification evidence — post-v0.7.0 state of main

**Dated: 2026-12-16. Source: `main` at `8049d24` (clean tree at start), plus the
packaging fix this run produced (uncommitted working-tree changes listed
below).** This is the evidence behind the refreshed
[progress snapshot](../guides/progress.md) and the
[next-steps plan](../plans/2026-12-16-next-steps.md). It re-establishes the
verification the roadmap last recorded on 2026-09-20 at `f832204`, now two
releases later.

## Environment

- Python 3.12.3 in `.venv-ci` (pytest 9.0.2, xdist 3.8.0, asyncio 1.3.0,
  timeout 2.4.0, cov 7.1.0, editable SDK). `.venv` is a newer uv venv
  (3.12.12) **without** pytest plugins — it cannot run the suite.
- Node v22.23.4 (matches the CI pin). Docker daemon reachable.
- Global Playwright is 1.64.1 (wants chromium-1248); the CI pin is 1.58.2.
  The smoke was run with 1.58.2 installed under `/tmp` via `NODE_PATH`;
  nothing was added to `package.json` or the repo.

## Results

| Check | Command | Result |
|---|---|---|
| Full suite (parallel) | `.venv-ci/bin/python -m pytest -q -n auto -k "not integration"` | **3,733 passed, 20 skipped** in 23.05 s |
| Full suite (serial, fresh bytecode) | same, `-n 0`, `PYTHONPYCACHEPREFIX=/tmp/pyc_clean` | **3,733 passed, 20 skipped, 70 deselected** in 3 m 09 s |
| Contract gate | `.venv-ci/bin/python scripts/hooks/check_api_contract.py` | **pass** — 8 schemas, 3 enums, 120 field types, 8 payloads, **74 routes**, 0 drifts |
| Browser smoke (Q11) | `NODE_PATH=/tmp/pwsetup/node_modules node scripts/browser_smoke.mjs` | **PASS** in 11.5 s — contradicted finding → evidence link → correct event, delayed-response loading state, restore boundary, zero console errors |
| Install smoke | `SMOKE_KEEP_TMP=1 SMOKE_SKIP_DOCKER=1 scripts/install_smoke.sh` | **PASSED** — wheels build the publish way, fresh venv, keyless trace, restart persistence, bundled UI 200, wheel audit OK |
| Installed-wheel evidence proof | kept smoke venv, cwd `/tmp`, `PYTHONPATH` unset | **PASS** — `peaky-peek-evidence --help`, `keygen`, demo (`INTEGRITY PASS / COVERAGE COMPLETE / OUTCOMES 3 known`), manual `verify` exit 0; tampered package exit 1 with `event_hash_mismatch`, `event_signature_invalid`, `chain_broken`; `evidence/` (18 files) and both entry points present in the wheel |
| Docker slice | documented step 10 of the smoke, repo `Dockerfile` | **FAILED** → root-caused → **fixed and re-verified** (below) |

Skip breakdown (20): 17 × `pydantic_ai is not installed` (CI pip-installs it;
these execute in real CI, so local pass counts are not CI-comparable),
2 × `redis` missing (CI job installs it), 1 × intentional
(`tests/test_package.py` isolation-only). The `redis` dependency is declared —
the server package's `cloud` extra carries `redis[hiredis]>=5.0`; only the
local dev venv lacks it.

## Docker regression found and fixed

The v0.7.0 container image was **broken at import**:
`peaky-peek` → `api.main` → `api.evidence_routes` → `evidence.adapter` →
`ModuleNotFoundError: No module named 'evidence'`. Root cause: the Dockerfile
copies `agent_debugger_sdk, api, auth, collector, redaction, storage` but not
`evidence/`, while `pyproject-server.toml` ships `evidence` in the wheel. The
docker slice of the install smoke catches this, but it is not wired into CI,
so the release shipped without noticing.

Fix and proof (this working tree):
- `Dockerfile`: added `COPY evidence/ ./evidence/`.
- Counterfactual by the verification run confirmed the single line is
  sufficient; after the fix, a fresh `docker build` + container run gave:
  `/health` 200, `GET /api/evidence/packages` → `[]`, `/ui/` 200,
  `docker exec … peaky-peek-evidence --help` OK.
- Guard: `tests/test_dockerfile_packaging.py` statically compares the
  `pyproject-server.toml` package list against Dockerfile `COPY` directories
  (both directions), so this drift class fails in the normal suite.

Also fixed in the same pass: `examples/09_evidence_box.py` unconditionally
inserted the repo root on `sys.path`, which silently shadowed the installed
wheel during the "installed artifacts" proof. It now inserts the repo root only
when `evidence` is not importable (source checkout), so an installed-wheel run
genuinely exercises site-packages.

## Advisory findings (not actioned here)

- `MISSING alembic.ini` in both wheels — runtime sets `script_location`/`url`
  explicitly; documented as an advisory in the wheel audit.
- Sdists are 94–95 MB because build artifacts other than `frontend/dist`
  (/docs media, `.gnhf`, `.omc`, `.claude`, `adws`, tests) are not excluded;
  wheels are clean. Candidate for a future `sdist` exclude list.
- ~10k stale `.pyc` files embed an old absolute path; pytest's prints are
  confusing but results are identical with fresh bytecode (verified serially).
- Global Playwright/CI pin mismatch is environmental; the CI pin runs green.

## Working-tree changes made by this verification

Code: `Dockerfile` (COPY evidence), `examples/09_evidence_box.py` (conditional
`sys.path`), `api/cli.py` (`peaky-peek doctor`), `pyproject.toml` +
`pyproject-server.toml` (sdist excludes: server sdist 94–95 MB → 2.1 MB,
round-trip sdist→wheel verified with frontend/dist and both entry points),
`scripts/pilot_measure_gateway.py` (latency harness; first run: p95 overhead
1.78 ms on the fake server).

Tests: `tests/test_dockerfile_packaging.py`, `tests/test_doctor.py`.

Docs: this note, [developer gaps](2026-12-16-developer-gaps.md),
[pilot checklist](../pilots/evidence-box-pilot.md),
[docs refresh](../ROADMAP.md), [progress](../guides/progress.md),
[next-steps plan](../plans/2026-12-16-next-steps.md), CHANGELOG Unreleased.
No commits or pushes.
