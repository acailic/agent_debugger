# Implementation progress

**Verified: 2026-12-16. Source: `main` at `8049d24` plus the same-day Docker
packaging fix. Latest release: v0.8.0 (both packages).**

The [roadmap](../ROADMAP.md) owns priorities and acceptance gates. This page is
its concise implementation snapshot. The September queue items through Q15 have
closed; what remains is the pilot gate (Q16), a handful of "first slice"
extensions, and the post-Evidence-Box plan in
[plans/2026-12-16-next-steps.md](../plans/2026-12-16-next-steps.md).

## Completed, within the stated scope

| Capability | What is complete | Evidence / remaining boundary |
|---|---|---|
| CI isolation repair (Q01) | Lifespan engine cleanup, idempotent per-process test setup and correct xdist worker variable | `09ec3dc`; [root-cause record](../../DISCOVERIES.md). Issue #324 is closed |
| CI recovery gate (Q02) | Three consecutive successful Python 3.10/3.11/3.12 matrices and dependency-security jobs | [Run evidence](../research/2026-09-20-planning-evidence.md#delivery-refresh-after-the-fixes) |
| Contract gate (Q04) | Live model fields, enums, frontend HTTP routes/methods, payload fixtures with required/nullability and type checks, 56 mutation tests | `ac819c0`, `e116a49`; 8 schemas, 3 enums, 74 routes, 0 drifts re-verified 2026-12-16 |
| Who&When protocol correction (Q05/E0) | Global indexing, exact named metrics, pinned corpus provenance and result manifest | [Artifact](../../benchmarks/results/who_when/2026-09-20-global-protocol.json); native-engine accuracy remains unevaluated |
| Trace model and manual recording | Typed events, decisions, checkpoints, context and recording primitives | [Core audit](../research/2026-09-19-core-status.md); complete delivery is separate |
| Recorded-event investigation | Session inspection, replay/filtering/comparison and recorded-event stepping | [Core audit](../research/2026-09-19-core-status.md); these operations do not resume agent execution |
| Semantic restore server API and SDK (Q10) | SDK calls authenticated semantic restore, adopts returned IDs/provenance and labels legacy fallback | `e61f04d`; agent continuation remains W04 |
| Explicit no-key endpoint delivery (Q09) | Standalone configured endpoint delivers persisted traces; disabled/no-endpoint controls pass | `bd37ce0` |
| Configured redaction boundaries (Q08) | Stored events, live fan-out, checkpoints, session config and NDJSON spill share one policy | `7f95046`; policy is opt-in |
| Deterministic analysis surfaces | Audit, claim verification, evidence graph, narratives, drift and advisory trust bands | [Intelligence audit](../research/2026-09-19-intelligence-status.md); calibrated probabilities are separate claims |
| Science foundations (v0.6.0) | STAMP/MAST failure typing with rule derivations, latent conditions, program slices + damage radius, claim-verification fractions, Tarantula spectrum, `pass^k` reliability | [CHANGELOG](../../CHANGELOG.md); 32 [paper notes](../papers/README.md) |
| Regression laboratory (Q14 first slice) | Committed sanitized baseline bundles gate engine changes in CI; spectrum + reliability on bundle reports | `c61c838`; multi-baseline suites remain |
| Agent Evidence Box (v0.7.0) | MCP gateway (stdio, fail-closed, idempotency keys, binding approval), atomic Ed25519 chain ledger, independent checkpoint store, package exporter, offline CLI with full tamper matrix, investigation adapter + API + Audit UI panel | [Runbook](../evidence-box.md), [verification](../research/2026-12-16-verification.md); transport is stdio-only and the staging pilot has not run |
| Installed artifacts (Q12 + v0.7 proof) | Both wheels build the publish.yml way, install into a fresh venv outside the checkout, trace/restart/bundled-UI pass, Docker slice passes; `peaky-peek-evidence` proven from the installed wheel on 2026-12-16 | [Verification](../research/2026-12-16-verification.md); Docker image required a `COPY evidence/` fix; CI automation of the smoke is still a follow-up |
| Browser workflow (Q11 first slice) | Real headless-chromium journey: contradicted finding → evidence link → restored-session boundary, delayed-response survival, zero console errors; CI job wired | `c51ce63`; re-verified 2026-12-16; multi-browser and hosted-mode journeys remain |
| Real-service Redis (Q13) | Bounded queues, reconnect, documented durability limits; non-skipping CI job with real redis green | `e8e6696`; PostgreSQL recovery remains unverified |

## Partial or not yet verified

| Area | Current limitation | Roadmap work |
|---|---|---|
| Evidence Box pilot (Q16) | No customer team, no staging run, no measured latency or investigation-time numbers | [Next-steps plan](../plans/2026-12-16-next-steps.md) tracks B/C |
| Evidence gateway transport | stdio **and streamable HTTP upstream** (delivered 2026-12-16; bearer-in-env, JSON + SSE, session header; mTLS and remote-latency measurement remain) | G1 in [developer gaps](../research/2026-12-16-developer-gaps.md) |
| Delivery recovery | Retry and partial-write recovery exist; pending memory batches are not crash-durable | W02 |
| Framework continuation | Generic runtime continuation and cached tool/model replay are not implemented | W04 |
| Hosted identity and ownership | Real hosted-startup e2e green; tenant-scoped analytics store and SSE cursor recovery remain | W10 |
| Failure memory and clustering | Components exist; measured retrieval quality and retention lifecycle remain | W06 / W11 |
| Framework and OTel coverage | 8+1 auto-patch adapters (OpenAI Agents SDK and LangGraph added 2026-12-16; **no Claude Agent SDK or ADK adapter**); OTel: export module plus conservative OTLP/JSON **import** (no protobuf endpoint, no versioned gen_ai mapping yet) | G2–G5 in [developer gaps](../research/2026-12-16-developer-gaps.md), W07 |
| Teams, billing and adoption | Hosted product surfaces are not implemented; repeat use and willingness to pay are unmeasured | W12 |

## Next work

Follow the [2026-12-16 next-steps plan](../plans/2026-12-16-next-steps.md):
Track A verification is done (see the dated evidence note); Track B (pilot kit)
and Track C (customer gate) come next; Track D holds the engineering queue.
The [developer gap analysis](../research/2026-12-16-developer-gaps.md) ranks the
adoption gaps (gateway HTTP transport first for the pilot, then the OpenAI
Agents SDK adapter).

## Validation and maintenance

2026-12-16 at `8049d24` (Python 3.12.3, `.venv-ci`): full suite **3,733 passed,
20 skipped** (parallel 23 s / serial 3 m 09 s; 17 pydantic-ai and 2 redis
skips are environment-only — CI installs those); contract gate 74 routes /
0 drifts; real-browser smoke passed in 11.5 s with zero console errors;
install smoke passed (wheels, fresh venv, restart persistence, bundled UI,
wheel audit); `peaky-peek-evidence` proven from the installed server wheel
(demo + manual verify, tamper matrix). The Docker slice initially failed on
`ModuleNotFoundError: evidence` — root cause was the Dockerfile missing
`COPY evidence/`; fixed, guarded by `tests/test_dockerfile_packaging.py`, and
the container re-verified. Commands and limits:
[verification evidence](../research/2026-12-16-verification.md).

Update this page when a roadmap acceptance gate passes or new evidence changes a
capability's scope. Link the commit and validation artifact. Keep historical
audit dates visible.
