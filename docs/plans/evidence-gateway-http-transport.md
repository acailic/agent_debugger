# Evidence gateway: HTTP transport design brief (G1)

**Dated: 2026-12-16. Status: upstream HTTP DELIVERED 2026-12-16**
(`HttpUpstream` in `evidence/gateway/rpc.py`, `upstream` config section,
runtime bearer resolution, tests in `tests/evidence/test_http_upstream.py`).
The agent→gateway side remains stdio by design. Open questions below marked
"deferred" still apply (mTLS, server-identity re-approval details, remote
latency measurement in the pilot). Gap **G1** in the
[developer gap register](../research/2026-12-16-developer-gaps.md): the v0.7.0
gateway is JSON-RPC 2.0 over stdio only (`evidence/gateway/proxy.py`,
`evidence/gateway/rpc.py`), so remote MCP servers — the enterprise norm — cannot
sit behind it. This brief scopes the work so the pilot's transport decision
(checklist section 0) can be made and delivered without redesigning the trust
model.

## What must not change

The Evidence Box contract is transport-agnostic and should stay that way:
decision persisted **before** forwarding (fail closed), observed outcome
persisted **before** the client sees it, `unknown` on upstream loss with no
automatic retry, idempotency-key injection, per-execution Ed25519 chain,
independent checkpoints, offline-verifiable packages. Transport work must not
touch `evidence/schema.py`, `signing.py`, `ledger.py`, `checkpoint.py`,
`package.py`, `verify.py`, or the verifier CLI.

## Two directions, two problems

The gateway currently assumes **agent is the client, upstream is stdio**. Remote
MCP servers split this into two independent questions:

| Direction | Question | Pilot reality |
|---|---|---|
| **Upstream** (gateway → tool server) | Speak streamable HTTP to a remote MCP server instead of spawning a subprocess | Almost certainly required — enterprise MCP servers run behind internal HTTP endpoints |
| **Downstream** (agent → gateway) | How does the agent reach the gateway? | stdio may remain fine (the agent is local to the gateway); an HTTP front can come later |

**Recommendation: implement upstream HTTP only for the first slice.** Keep the
agent→gateway direction unchanged (stdio). That preserves the pilot's trust
boundary — the gateway is still the only process the agent can talk to — and
avoids building a public-facing server before demand exists.

## Proposed upstream transport

`evidence/gateway/rpc.py` already isolates upstream interaction behind
`StdioUpstream` with a narrow contract: `initialize`, `request`,
`UpstreamLost` on timeout/EOF after send. Add `HttpUpstream` alongside it:

- **Transport:** MCP streamable HTTP (POST JSON-RPC to one endpoint; SSE
  responses when the server streams) — the same protocol version already
  pinned (`2025-06-18`), so schema/binding code is unchanged.
- **`initialize`:** real MCP initialize handshake over HTTP; capture server
  identity (URL + server `name`/`version`) for the binding's
  `approved_server` — this replaces the declared identity used for stdio.
- **Timeouts:** request timeout maps to `UpstreamLost` with the same fail-closed
  semantics; any non-2xx response after the request was sent is `UpstreamLost`
  (outcome may or may not have been applied — never retried automatically).
- **Auth:** static bearer header from the launcher JSON
  (`upstream_auth: {type: bearer, token_env: "..."}`); token resolved from the
  environment at startup, never written to launcher JSON, evidence, or logs.
  mTLS is an open question (see below).

## Configuration surface

Extend `GatewayConfig.upstream_command` with a discriminated upstream section:

```json
"upstream": {
  "transport": "http",
  "url": "https://mcp.internal.example/mcp",
  "auth": {"type": "bearer", "token_env": "MCP_UPSTREAM_TOKEN"},
  "timeout_s": 10.0
}
```

`upstream_command` remains valid (deprecated alias for
`{"transport": "stdio", "command": [...]}`) so existing pilots keep working.
Unknown transport values must refuse to start — fail closed, matching the
gateway's existing posture.

## Trust-boundary consequences to decide (open questions)

1. **Server identity.** For stdio, "approved server" is largely advisory
   (we spawned it). For HTTP, the URL + TLS + server self-description is the
   identity. Decide whether the binding stores `url` + `server_name` + the
   tool list hash, and what re-approval triggers (URL change, TLS error,
   schema drift).
2. **mTLS vs bearer.** Bearer-in-env is the minimum; mTLS may be required by
   enterprise ingress. Scope mTLS in the pilot if the customer's ingress
   already terminates TLS mutually; otherwise defer.
3. **Latency.** Remote calls add network RTT, which swamps the gateway's own
   overhead (~1.8 ms p95 on the fake server per
   `scripts/pilot_measure_gateway.py`). The ≤ 50 ms p95 target applies to
   **gateway-added** latency; the harness must be run from the gateway host
   with the real upstream URL to report the true split.
4. **Retries at the HTTP layer.** The MCP client library may retry
   connection-level failures; the gateway must disable automatic retry after
   forwarding (same rule as stdio `UpstreamLost`).
5. **Outcome knownness.** Truncated SSE streams / connection drops after
   request send are `unknown` outcomes — verify against the target log via the
   call id + idempotency key, per the pilot checklist.

## Test plan (mirrors the stdio matrix)

- Unit: fake HTTP MCP server (local uvicorn in tests) — allow, deny, unknown
  after post-send failure, timeout, 5xx, auth header passthrough.
- Contract: same `SignedEventRecord` chain verifies offline after an HTTP run;
  package from HTTP upstream verifies with the unchanged CLI.
- Negotiation: server advertising a different protocol version must fail
  initialize (no silent downgrade).
- Regression: `StdioUpstream` matrix unchanged; launcher compatibility for
  `upstream_command`.

## Acceptance gate

1. One remote MCP server (staging) runs behind the gateway with the identical
   staging call set from the pilot checklist, all expectations met.
2. `peaky-peek-evidence verify` passes the resulting package offline with no
   schema changes; a tampered copy fails identically.
3. Latency report from the gateway host shows gateway-added p95 within the
   pilot target, separate from upstream RTT.
4. Token never appears in ledger, package, or logs (sentinel test).

## Effort and sequencing

M (transport + config + fake-server tests + one real staging run). Depends on
the pilot's transport decision (checklist section 0). Do **not** start before
that decision; if the pilot team has a stdio-capable tool, run the pilot first
and revisit after the go/no-go.
