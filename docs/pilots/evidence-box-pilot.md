# Evidence Box pilot checklist

Operating checklist for the time-boxed staging pilot described in
[the Evidence Box plan](../plans/agent-evidence-box.md) (weeks 4–6) and
tracked as Q16 in the roadmap. One controlled MCP flow, synthetic data, one
auditor verifying offline on a separate machine. Everything here assumes the
v0.7.0 runbook in [docs/evidence-box.md](../evidence-box.md) is the reference
for commands and file formats.

## 0. Decision record — fill this in before scheduling work

| Decision | Choice | Owner | Date |
|---|---|---|---|
| Target MCP tool + staging dataset (synthetic) | | | |
| MCP transport: stdio (gateway spawns the server) or remote HTTP | | | |
| Gateway host (staging) + who administers it | | | |
| Audit-team checkpoint store location (separate machine/user) | | | |
| Package retention period + deletion owner | | | |
| Measured question the pilot must answer faster | | | |

**Transport matters.** The v0.7.0 gateway speaks JSON-RPC over stdio only
(`evidence/gateway/__init__.py`). If the pilot server is remote
(streamable HTTP — the enterprise norm), that is gap **G1** in the
[developer gap register](../research/2026-12-16-developer-gaps.md): schedule
the transport slice *before* the pilot, or run the first pilot against a
stdio-capable tool.

## 1. Roles

| Role | Responsibility |
|---|---|
| Platform engineer | Deploys the gateway, controls the target-service access policy (target accepts mutations **only** from the gateway identity), runs the staging call set |
| Audit user | Holds the checkpoint store + public-key registry, receives packages, verifies offline, signs off |
| Peaky Peek operator | Exports packages into `EVIDENCE_PACKAGE_DIR`, links verification to the investigation timeline |

## 2. Prerequisites checklist

- [ ] Target service rejects direct calls from the agent identity (verified,
      with the rejection recorded)
- [ ] Gateway key generated on the gateway host; private key `0600`; public
      key registry entry handed to the audit user (`peaky-peek-evidence keygen --role gateway`)
- [ ] Checkpoint store initialized on the audit-team side (separate directory,
      database and key — never on the gateway host)
- [ ] Approved tool bindings recorded: tool name + input-schema hash + approved
      server identity (`config_version`); schema changes require re-approval
- [ ] Synthetic dataset staged; no production data in prompts, arguments or
      outcomes
- [ ] Package retention decision recorded (section 0)
- [ ] Redaction policy decided for any allow-listed payload fields

## 3. Staging call set (the acceptance matrix)

Run this exact set against staging and keep the gateway ledger + target-service
log for reconciliation:

| # | Call | Expected gateway record | Expected target effect |
|---|---|---|---|
| 1 | Allowed `tools/call` | decision `allow` persisted **before** forwarding; outcome persisted before client sees it | one mutation |
| 2 | Denied tool (not in bindings) | decision `deny` persisted; nothing forwarded | none |
| 3 | Client retry with the **same** idempotency key | second decision + outcome recorded | target applied it **once** |
| 4 | Interrupt upstream **before** forwarding completes | outcome `unknown` if anything was sent; no automatic retry | verify against target log |
| 5 | Interrupt client **after** outcome persisted | outcome recorded and complete | one mutation |
| 6 | Forged/tampered package copy | offline verify exit 1 (integrity FAIL) | none |

**Gate:** 100% of supervised mutations have a prior durable decision record;
a same-key retry never duplicates a mutation; the target service refuses the
agent's own identity.

## 4. Reconciliation protocol

1. Export the package and the final checkpoint
   (`CheckpointStore.finalize` + `dump_checkpoint`, `export_package` — see the
   runbook, or run `python3 examples/09_evidence_box.py` first as a dry run).
2. Pull the target service's own audit log for the same call window.
3. Compare per call: gateway `call_id`, mutation count, timestamps. Every
   target mutation must map to exactly one gateway outcome; a package without
   its final checkpoint must show as **incomplete** to the verifier.
4. Record the numbers in the pilot report (mutations supervised / with prior
   record / duplicated).

## 5. Measurement protocol

**Gateway latency** — run on the staging gateway host:

```bash
python3 scripts/pilot_measure_gateway.py --iterations 200 --out pilot-latency.json
```

This reports direct-upstream vs gateway p50/p95 for the same tool call with the
durable runtime enabled (signing + `synchronous=FULL` SQLite ledger), and
states whether the overhead is within the plan's ≤ 50 ms p95 working target.
The script measures the gateway logic and durable writes; transport framing is
excluded on both sides. Repeat at the pilot's expected concurrency and record
the command + report path.

**Investigation time** — pick one concrete audit question (e.g. "which agent
run changed claim CLM-1042's status, under which policy, and did the response
prove it?"). Have the auditor time the answer:

| Run | Process | Time to answer | Correct? |
|---|---|---|---|
| 1 | Existing process (scattered logs / manual correlation) | | |
| 2 | Evidence Box package + offline verify + Peaky Peek timeline | | |

The plan's working target is **≥ 30% faster with equal accuracy**; treat it as
a hypothesis the pilot confirms or refutes, not a promise.

## 6. Audit handoff

- [ ] Package directory (`manifest.json`, `events.ndjson`, signature) copied to
      the audit user; checkpoint dumped separately via the audit-controlled store
- [ ] Expected-executions list (`--expected-executions`) handed over out-of-band
- [ ] Auditor runs `peaky-peek-evidence verify` on **their own machine** and
      reports the three verdicts (INTEGRITY / COVERAGE / OUTCOMES) + RESULT
- [ ] Operator opens the same event in the Audit UI (EvidencePanel) and shows
      the cryptographic verdict **next to** — not merged with — the behavioral
      assessment
- [ ] Auditor confirms the event found in the UI is the one they verified offline

## 7. Failure playbook

| Symptom | Meaning | Action |
|---|---|---|
| Package has no final checkpoint | Gateway crashed or was interrupted; nothing was finalized (by design) | Mark package incomplete; reconcile unknown outcomes against the target log; do **not** re-export as complete |
| `unknown` outcome recorded | Upstream lost after forwarding | Reconcile with target log using the call id + idempotency key; never auto-retry the mutation |
| Verifier: unknown key | Package signed by a key outside the registry | Compare `key_id` with the registry; retired keys must remain in it |
| Verifier: hash/chain failure | Tamper or corruption | Preserve the package as evidence; investigate ledger + checkpoint store |
| Schema-drift denial after a tool update | Binding no longer matches approved schema | Re-approve the binding explicitly; do not auto-accept |

## 8. Exit criteria (the go/no-go)

- 100% prior-durable-record coverage on the staging call set, reconciled
- Same-key retry produced one mutation
- Auditor verified a package unaided on another machine and matched the event
  in the UI
- Both measured numbers recorded (gateway p95 overhead; investigation time)
- Written decision in `docs/research/`: **go** (paid next step / expanded
  pilot) or **no-go** (return to customer conversations per the plan's
  commercial gate)
