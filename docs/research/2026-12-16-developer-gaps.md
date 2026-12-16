# Developer-needs gap analysis — what agent teams need that we don't ship yet

**Dated: 2026-12-16. Source: `main` at `8049d24` + external signals gathered the
same day.** This note complements [framework-adapters-research.md](framework-adapters-research.md)
(Sept 2026 download data) with a December market check and focuses on gaps that
block adoption of the two shipped pillars — the audit console (v0.6) and the
Evidence Box (v0.7). It proposes work; it does not redefine the roadmap's
workstreams.

## Verified inventory of integration surfaces

| Surface | What exists | Verified at |
|---|---|---|
| Auto-patch adapters (7) | OpenAI API SDK, Anthropic API SDK, LangChain, LlamaIndex, CrewAI, AutoGen, PydanticAI | `agent_debugger_sdk/auto_patch/adapters/` |
| Explicit adapters | LangChain handler, PydanticAI instrumentor, Hindsight | `agent_debugger_sdk/adapters/` |
| LangGraph | **not supported** (no dedicated adapter; LangChain runnables only) | `docs/adapters/capability-matrix.md:33` |
| OpenAI Agents SDK / Claude Agent SDK / Google ADK / Mastra | **no adapter** (grep: no references) | repo-wide grep |
| OTel | **export only, optional and partial**; no inbound ingestion; mapping (W07) still a plan | `agent_debugger_sdk/telemetry/__init__.py`, ROADMAP:80 |
| Evidence gateway transport | **JSON-RPC 2.0 over stdio only** — one client, one spawned upstream (protocol 2025-06-18) | `evidence/gateway/__init__.py:3`, `evidence/gateway/rpc.py:39` |
| Language coverage | Python only — no JS/TS SDK or client | repository |

## External demand signals (December 2026)

- **The agent-framework center of gravity moved.** OpenAI Agents SDK (~19.8M
  monthly downloads in Sept per our own research; 30.9k GitHub stars by
  [Firecrawl's December comparison](https://www.firecrawl.dev/blog/best-open-source-agent-frameworks)),
  Claude Agent SDK, Google ADK, LangGraph and TypeScript's Mastra now lead
  framework comparisons ([Morph](https://www.morphllm.com/ai-agent-framework),
  [agentmail](https://www.agentmail.to/blog/best-ai-agent-frameworks-2026)).
  None of the four leads has a Peaky Peek adapter.
- **OTel GenAI conventions are still formally unstable.** "As of mid-2026, no
  `gen_ai.*` attribute is stable"
  ([praesidia.ai](https://praesidia.ai/blog/opentelemetry-genai-semantic-conventions-status),
  [OTel blog](https://opentelemetry.io/blog/2026/genai-observability/)).
  Tracing coverage matters, but betting the schema on unstable names is risky.
- **MCP audit is an acknowledged enterprise pain, which validates the Evidence
  Box.** Documented pains: audit logs "scattered across dozens of servers in
  inconsistent formats" and incident correlation "takes weeks"
  ([SAP community, Jan 2026](https://community.sap.com/t5/artificial-intelligence-blogs-posts/8-critical-pain-points-of-mcp-in-an-enterprise/ba-p/14303370));
  the four post-incident questions are who called what, with what credentials,
  which policy, and what result
  ([dev.to MCP observability guide, Apr 2026](https://dev.to/supertrained/mcp-observability-logging-auditing-and-debugging-agent-server-interactions-in-production-14g2)).
  Remote (HTTP) MCP servers are the production norm — the corporate MCP problem
  is about dozens of *remote* servers, not locally spawned ones.
- **Vendor-hosted tracing is the default competitor behavior** (OpenAI Agents
  SDK ships built-in tracing to the OpenAI platform). The local-first,
  report-anywhere angle remains our differentiator — but only if the same agent
  frameworks are covered.

## Gap register

| # | Gap | Who feels it | Severity | Effort |
|---|---|---|---|---|
| G1 | Evidence gateway is stdio-only; remote/streamable-HTTP MCP servers (the enterprise case) can't sit behind it — **upstream HTTP delivered 2026-12-16**: `HttpUpstream`, `upstream` config section, fail-closed bearer resolution, JSON + SSE responses, session header propagation; mTLS and remote-latency pilot measurement remain | Pilot customers; platform teams | **Reduced to pilot-dependent** | M (done; mTLS deferred) |
| G2 | No OpenAI Agents SDK adapter (largest uncovered framework by volume) — **run-level adapter added 2026-12-16**, mock-tested; real-SDK run and Responses-API model-call capture remain | New evaluators; teams leaving hosted tracing | High → reduced to Medium remainder | M (done: S–M; remainder: S) |
| G3 | LangGraph not supported despite being the orchestration layer of our largest adapter's ecosystem — **dedicated run-level adapter delivered 2026-12-16** (`Pregel.invoke/ainvoke` → `langgraph.invoke` spans, real-graph test in CI); node-level events still come from the LangChain handler | Existing LangChain users doing multi-agent | Medium → reduced | S done; node-level capture is LangChain-handler territory |
| G4 | No Claude Agent SDK, Google ADK, Mastra/TS coverage | Framework-diverse teams; watch list | Medium (watch) | L each |
| G5 | No inbound OTel ingestion; export-only telemetry — **OTLP/JSON importer delivered 2026-12-16** (`agent_debugger_sdk/telemetry/otlp.py`: trace/span ids preserved as attributes, one event per span, documented operation mapping); OTLP/protobuf endpoint and a versioned mapping remain | Teams with existing APM pipelines (Datadog, Honeycomb, Phoenix) | Medium → reduced | M (done: S–M; remainder: M) |
| G6 | No fleet view across gateways/engines — package list is one directory per deployment | Enterprises with "dozens of MCP servers" | Medium (post-pilot) | M |
| G7 | No JS/TS SDK | Mastra/Node/Vercel AI SDK teams | Medium (later) | L |
| G8 | Small DX gaps: no `peaky-peek doctor` preflight; Redis only ships in the server `cloud` extra, so local dev/test venvs skip both Redis modules unless CI-style extras are installed | New users diagnosing setup; contributors | Low | S |

## Prioritized recommendations

1. **G1 — HTTP transport for the gateway, scoped to the first real pilot.**
   Do not build it speculatively; make the pilot's transport an explicit
   decision in the pilot checklist (Track B). If the pilot team's MCP server is
   remote (most likely, per the enterprise evidence), G1 becomes the top
   engineering item immediately after Track A/C commitment. Trust-boundary
   consequences (gateway auth, per-deployment identity) must be designed in the
   same slice, not bolted on. A decision-ready scope is in the
   [HTTP transport design brief](../plans/evidence-gateway-http-transport.md).
2. **G2 — OpenAI Agents SDK adapter.** Highest coverage-per-effort adoption
   lever: one adapter opens the #2 framework, and its users are primed to look
   for local alternatives to hosted tracing. Native events: agent runs,
   handoffs, tool calls, guardrails → our typed events.
3. **G3 — LangGraph adapter.** Larger effort; extend the LangChain handler to
   graph nodes/edges/state transitions rather than a new framework package.
4. **G5 — Inbound OTel ingestion, *conservative*.** Accept `gen_ai.*` spans as
   imported (generic) events preserving source IDs — exactly the W07
   "no invented provenance" rule — and keep the native evidence-rich path
   primary. Revisit a full versioned mapping when the semconv stabilizes.
5. **Defer G4/G7** until two independent adopters ask; Mastra/TS is a separate
   SDK, not an adapter.
6. **G8 — quick wins while the above are scoped.** `peaky-peek doctor`
   (check DB, port, UI assets, evidence dir, keys) is under a day and removes
   real first-run friction. The Redis extra already exists (`cloud`); document
   it in the contributor setup instead of adding a duplicate.

## Cross-check against the pilot plan

The [Evidence Box plan](../plans/agent-evidence-box.md) picked stdio for the
Weeks 2–3 slice deliberately ("one agreed protocol version and transport") —
G1 is consistent with that plan, not a contradiction: the transport choice was
deferred to the pilot, and the pilot now needs the decision recorded. G6 aligns
with the plan's checkpoint-coverage concern and should be revisited only after
one pilot produces real package volumes.

## Sources

- Repo: `evidence/gateway/rpc.py` (stdio upstream), `docs/adapters/capability-matrix.md`
  (LangGraph unsupported), `agent_debugger_sdk/telemetry/__init__.py` (export-only),
  `docs/research/framework-adapters-research.md` (download volumes).
- External: [OTel GenAI semconv status (praesidia, 2026-08)](https://praesidia.ai/blog/opentelemetry-genai-semantic-conventions-status),
  [OTel GenAI observability blog (2026-05)](https://opentelemetry.io/blog/2026/genai-observability/),
  [SAP: 8 MCP enterprise pain points (2026-01)](https://community.sap.com/t5/artificial-intelligence-blogs-posts/8-critical-pain-points-of-mcp-in-an-enterprise/ba-p/14303370),
  [MCP observability guide (dev.to, 2026-04)](https://dev.to/supertrained/mcp-observability-logging-auditing-and-debugging-agent-server-interactions-in-production-14g2),
  [Firecrawl agent frameworks (2026-12)](https://www.firecrawl.dev/blog/best-open-source-agent-frameworks),
  [Morph agent frameworks 2026](https://www.morphllm.com/ai-agent-framework),
  [agentmail framework test (2026-07)](https://www.agentmail.to/blog/best-ai-agent-frameworks-2026).