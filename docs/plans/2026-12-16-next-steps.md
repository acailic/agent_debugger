# Next steps — post-Evidence-Box plan

**Dated plan: 2026-12-16. Source: `main` at `8049d24` (clean working tree).**
Latest release: v0.7.0 (2026-11-11). This plan snapshots where the project
stands and proposes the next slices. The [roadmap](../ROADMAP.md) still owns
long-term priorities and acceptance gates; this document does not create a
second queue — it reconciles the roadmap's September view with what shipped
in v0.6.0 and v0.7.0, and sequences the immediate work.

## Where we are

### Shipped since the roadmap's last verification (2026-09-20, `f832204`)

| Release | Capability | Evidence |
|---|---|---|
| v0.6.0 (2026-09-21) | Science foundations: STAMP/MAST/fault-side failure typing, latent conditions, program slices + damage radius, claim-verification fractions, Tarantula spectrum, `pass^k` reliability | [CHANGELOG](../../CHANGELOG.md), 32 [paper notes](../papers/README.md) |
| v0.7.0 (2026-11-11) | Agent Evidence Box: MCP stdio gateway (fail-closed, idempotency keys, binding approval), atomic SQLite Ed25519 chain ledger, independent checkpoint store, package exporter, `peaky-peek-evidence` offline CLI with full tamper matrix, investigation adapter + API + EvidencePanel, one-command demo | [CHANGELOG](../../CHANGELOG.md), [runbook](../evidence-box.md), `examples/09_evidence_box.py` |
| — | Week-1 gate deliverable of the Evidence Box plan: Obsign / Agent Flight Recorder / Golem comparison | [alternatives comparison](../research/2026-11-11-evidence-box-alternatives-comparison.md) |
| — | CI hygiene: npm-audit highs cleared, node pinned 22.23.4, browser-smoke on ubuntu-24.04 | `a76a569`, `fae2437` |

Against the [Evidence Box plan](agent-evidence-box.md): the **Weeks 2–3
engineering scope is delivered** (gateway, durable pre/post records, signing,
independent checkpoints, export, offline CLI, tamper matrix) and the
**Weeks 4–6 integration slice is delivered** (AuditPanel link, demo).
What has *not* happened is the pilot itself: no customer team, no staging
run against a real target service, no measured latency or investigation-time
numbers, and no recorded customer conversations.

### Known stale or open items

- Rolled forward from the September queue (now closed through Q15): remaining
  extensions are Q11's multi-browser/hosted journeys, Q12's CI automation of
  the install smoke (its Docker slice caught a real v0.7.0 packaging bug on
  2026-12-16), Q14's multi-baseline suites, and Q16 — the pilot — which is
  unverified. W02 (crash-durable delivery), W04 (controlled replay), W06
  (failure-memory lifecycle), W07 (OTel native wiring + inbound ingestion)
  and W10's remaining hosted scopes are still open per the roadmap.
- The 2026-12-16 verification run found and fixed the Docker image missing
  `COPY evidence/` (server crashed at import); see
  [verification evidence](../research/2026-12-16-verification.md).
- Full-suite, contract, browser, install-smoke and installed-wheel checks were
  re-run green on 2026-12-16; CI remains the authority for the CI-only
  selections (pydantic-ai tests, Redis service, 3.10/3.11 matrices).

## What we can do next

Four tracks, in proposed priority order. A and B are small and unblock
everything else; C is the commercial gate the Evidence Box plan itself
defines; D is the fallback engineering queue if C stalls.

### Track A — Re-verify the ground truth (1–2 days) — **DONE 2026-12-16**

1. ~~Run the full local suite, install smoke, contract gate and browser
   smoke; record results.~~ Done: 3,733 passed / 20 skipped; contract 74
   routes / 0 drifts; browser smoke green; install smoke green —
   [verification evidence](../research/2026-12-16-verification.md).
2. ~~Confirm `peaky-peek-evidence` runs from the installed server wheel.~~
   Done (demo + manual verify + tamper matrix from a fresh venv). Also fixed
   the Docker image (`COPY evidence/`) and the demo's unconditional
   `sys.path` insert; added `tests/test_dockerfile_packaging.py`.
3. ~~Refresh `docs/ROADMAP.md` + `docs/guides/progress.md`.~~ Done, same day.

**Acceptance:** met — dated evidence note exists; headers match `8049d24`;
installed-wheel verification passes on a clean venv.

### Track B — Pilot kit for the Evidence Box (2–4 days) — **CORE DELIVERED 2026-12-16**

Everything a platform engineer needs to run the pilot without us in the
room, per the plan's Weeks 4–6 gate:

1. **Pilot bundle** — delivered as
   [docs/pilots/evidence-box-pilot.md](../pilots/evidence-box-pilot.md):
   decision record, roles, prerequisites, staging call matrix, reconciliation
   protocol, audit handoff, failure playbook and go/no-go criteria, anchored
   in the runbook.
2. **Measurement harness** — delivered as
   `scripts/pilot_measure_gateway.py`: direct-vs-gateway p50/p95 with the
   durable runtime enabled, JSON report, explicit ≤ 50 ms p95 verdict.
   First run (fake server, 40 calls): overhead p50 1.28 ms / p95 1.78 ms.
   Investigation-time protocol is documented in the checklist (human-timed;
   no script).
3. **Reconciliation check** — protocol documented with a per-call comparison
   table; automating the target-log join stays pilot-specific (the target's
   log format varies per customer).
4. **Retention + rotation** — decision slots and key-rotation guidance in the
   checklist; the retention period itself is a pilot decision.

**Acceptance:** met for the kit; the pilot itself is Track C.

### Track C — Run the commercial gate (the plan's actual next gate)

The Evidence Box plan is explicit: further investment is gated on a real
team, not more engineering.

1. 3–5 conversations with teams already running MCP tools (insurance /
   claims-style mutation flows first, per the plan's first use case).
2. Land **one** team that will put one staging tool behind the gateway and
   include a platform engineer plus an audit user.
3. Time-boxed staging pilot using the Track B kit; auditor verifies a
   package unaided on another machine and opens the same event in the
   investigation UI.
4. Decision per the plan: measurable benefit + accepted paid next step →
   annual self-hosted license test; no team can adopt the gateway → stop
   Evidence Box expansion and return to customer conversations (Track D
   keeps the core product moving meanwhile).

**Acceptance:** recorded pilot report with the two measured numbers,
auditor sign-off, and an explicit go/no-go note in `docs/research/`.

### Track D — Engineering queue while C is in flight

Ordered by leverage toward the investigation workbench destination. Adoption
gaps G1–G8 are analyzed in the
[developer gap register](../research/2026-12-16-developer-gaps.md).

1. **G1 — Evidence gateway HTTP transport — DELIVERED 2026-12-16.**
   Upstream streamable HTTP (`HttpUpstream`, `upstream` config section,
   fail-closed bearer from env, JSON + SSE, session header propagation);
   agent→gateway side stays stdio. mTLS and remote-latency pilot measurement
   remain. Design record:
   [HTTP transport design brief](evidence-gateway-http-transport.md).
2. **G2 — OpenAI Agents SDK adapter** — largest uncovered framework by volume;
   native agent-run/handoff/tool/guardrail events. **Run-level adapter
   delivered 2026-12-16** (`Runner.run`/`run_sync` → `agent_start`/`agent_end`,
   mock-tested); remainder: verify against the real SDK and add
   Responses-API model-call capture.
3. **Q11 extension + EvidencePanel** — multi-browser and hosted-mode browser
   journeys, including the evidence panel added in v0.7.0 (the current smoke
   covers the audit/restore path only).
4. **Q12 extension — CI automation of the install smoke**, including the
   Docker slice that caught the v0.7.0 `COPY evidence/` bug.
5. **W02 crash-durable delivery** — disk spooling for pending SDK batches.
6. **G3 — LangGraph adapter — DELIVERED 2026-12-16.** Run-level spans on
   `Pregel.invoke/ainvoke` (`langgraph.invoke`), real compiled-graph test in
   CI; node-level events stay with the LangChain handler.
7. **G5 — Inbound OTel ingestion** — conservative `gen_ai.*` import preserving
   source IDs (W07's no-invented-provenance rule); full mapping waits for a
   stable semconv.
8. **G8 — `peaky-peek doctor`** preflight (DB, port, UI assets, evidence dir,
   keys) and contributor docs for the existing `cloud` extra.

Each item keeps the roadmap's existing acceptance gate; nothing here
redefines it.

## Explicitly out of scope for this plan

- Isolated-runtime supervision (shell/files/direct API coverage) — only
  after customers confirm the need, per the trust-boundary table.
- Merkle partial exports, extra transports, OEM distribution — post-pilot,
  demand-gated.
- Hosted teams/billing surfaces (W12) — after the local workbench workflow
  is complete and the pilot decision is made.

## Suggested sequence

```
Week 1      Track A (re-verify + docs refresh)
Week 1–2    Track B (pilot kit)          ─┐ parallel
Week 2+     Track C outreach             ─┘
Week 2+     Track D items 1–2 while awaiting pilot commitment
Gate        C decision → pilot expansion or D items 3–6
```