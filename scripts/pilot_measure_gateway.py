#!/usr/bin/env python3
"""Pilot latency harness for the Evidence Box gateway.

Measures gateway-added latency against the plan's working target
(``docs/plans/agent-evidence-box.md``: <= 50 ms extra at p95, gateway and
upstream measured separately):

- ``direct``  — call the MCP tool through ``StdioUpstream`` with no gateway.
- ``gateway`` — the same call through the in-process gateway
  (``handle_message``), with the durable runtime enabled: Ed25519 signing,
  SQLite chain ledger with ``synchronous=FULL``, decision persisted before
  forwarding, outcome persisted before returning.

Transport framing (one JSON line per message over stdio) is excluded from
both sides, so the delta isolates gateway logic + durable writes. Run from
the repository root; the fake MCP server is the demo fixture.

Usage:
    python3 scripts/pilot_measure_gateway.py --iterations 100 \\
        --out traces/pilot-latency.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from evidence.gateway import GatewayConfig, build_runtime, finalize_execution  # noqa: E402
from evidence.gateway.rpc import StdioUpstream  # noqa: E402
from evidence.gateway.runtime import write_launcher_example  # noqa: E402
from evidence.schema import ToolBinding  # noqa: E402

FIXTURE_SERVER = REPO_ROOT / "tests/evidence/fixtures/fake_mcp_server.py"
TOOL_NAME = "update_claim_status"
TARGET_P95_OVERHEAD_MS = 50.0


def _tool_arguments(prefix: str, index: int) -> dict[str, str]:
    return {"claim_id": f"{prefix}-{index:05d}", "status": "approved"}


def discover_binding() -> ToolBinding:
    upstream = StdioUpstream([sys.executable, str(FIXTURE_SERVER)], timeout_s=10.0)
    try:
        upstream.initialize({"name": "pilot-measure", "version": "0"})
        tools = {tool["name"]: tool for tool in upstream.request("tools/list", {})["result"]["tools"]}
        schema = tools[TOOL_NAME]["inputSchema"]
    finally:
        upstream.close()
    from evidence.schema import input_schema_hash

    return ToolBinding(
        tool_name=TOOL_NAME,
        input_schema_hash=input_schema_hash(schema),
        approved_server="pilot-fake-mcp",
        config_version="pilot-measure-v1",
    )


def _latency_ms(fn, warmup: int, iterations: int) -> list[float]:
    for index in range(warmup):
        fn(index)
    samples: list[float] = []
    for index in range(iterations):
        started = time.perf_counter()
        fn(index)
        samples.append((time.perf_counter() - started) * 1000.0)
    return samples


def _summary(samples: list[float]) -> dict[str, float | int]:
    ordered = sorted(samples)
    return {
        "n": len(samples),
        "p50_ms": round(statistics.median(ordered), 3),
        "p95_ms": round(ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))], 3),
        "mean_ms": round(statistics.fmean(ordered), 3),
    }


def measure_direct(warmup: int, iterations: int) -> list[float]:
    upstream = StdioUpstream([sys.executable, str(FIXTURE_SERVER)], timeout_s=10.0)
    try:
        upstream.initialize({"name": "pilot-measure", "version": "0"})

        def call(index: int) -> None:
            response = upstream.request(
                "tools/call",
                {"name": TOOL_NAME, "arguments": _tool_arguments("DIRECT", index)},
            )
            assert "result" in response, response

        return _latency_ms(call, warmup, iterations)
    finally:
        upstream.close()


def measure_gateway(warmup: int, iterations: int, workspace: Path) -> tuple[list[float], dict]:
    binding = discover_binding()
    launcher = write_launcher_example(
        workspace / "gateway.json",
        GatewayConfig(
            gateway_id="gw-pilot-measure",
            principal="svc-pilot",
            policy_version="pilot-measure-v1",
            config_version=binding.config_version,
            bindings=[binding],
            upstream_command=[sys.executable, str(FIXTURE_SERVER)],
            upstream_timeout_s=10.0,
        ),
        runtime={
            "gateway_key_pem": str(workspace / "gateway_key.pem"),
            "sink_db": str(workspace / "ledger.db"),
            "checkpoint_dir": str(workspace / "checkpoint-store"),
        },
    )
    runtime = build_runtime(launcher)
    gateway = runtime.gateway

    def send(message: dict) -> dict:
        response = gateway.handle_message(json.dumps(message))
        assert response is not None
        return response

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})

    def call(index: int) -> None:
        response = send({
            "jsonrpc": "2.0",
            "id": index + 10,
            "method": "tools/call",
            "params": {"name": TOOL_NAME, "arguments": _tool_arguments("GW", index)},
        })
        assert "result" in response, response

    samples = _latency_ms(call, warmup, iterations)
    finalize_execution(runtime)
    return samples, {"execution_id": gateway.execution_id, "key_id": runtime.signer.key_id}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--iterations", type=int, default=100, help="measured calls per side (default: 100)")
    parser.add_argument("--warmup", type=int, default=5, help="discarded warmup calls per side (default: 5)")
    parser.add_argument("--workspace", help="keep the gateway runtime here (default: a temp directory)")
    parser.add_argument("--out", help="write the JSON report to this path")
    args = parser.parse_args(argv)
    if args.iterations < 1 or args.warmup < 0:
        parser.error("--iterations must be >= 1 and --warmup >= 0")

    workspace = Path(args.workspace) if args.workspace else Path(tempfile.mkdtemp(prefix="pilot-measure-"))
    workspace.mkdir(parents=True, exist_ok=True)

    print(f"measuring {args.iterations} calls per side (+{args.warmup} warmup) against {FIXTURE_SERVER.name}")
    direct = _summary(measure_direct(args.warmup, args.iterations))
    gateway_samples, gateway_meta = measure_gateway(args.warmup, args.iterations, workspace)
    gateway = _summary(gateway_samples)

    overhead_p50 = round(gateway["p50_ms"] - direct["p50_ms"], 3)
    overhead_p95 = round(gateway["p95_ms"] - direct["p95_ms"], 3)
    within_target = overhead_p95 <= TARGET_P95_OVERHEAD_MS

    report = {
        "fixture": str(FIXTURE_SERVER),
        "iterations": args.iterations,
        "warmup": args.warmup,
        "direct": direct,
        "gateway": gateway,
        "overhead_p50_ms": overhead_p50,
        "overhead_p95_ms": overhead_p95,
        "target_p95_overhead_ms": TARGET_P95_OVERHEAD_MS,
        "within_target": within_target,
        "gateway_runtime": gateway_meta,
        "workspace": str(workspace),
    }

    print(f"{'side':<10}{'n':>5}{'p50 ms':>10}{'p95 ms':>10}{'mean ms':>10}")
    for name, row in (("direct", direct), ("gateway", gateway)):
        print(f"{name:<10}{row['n']:>5}{row['p50_ms']:>10.3f}{row['p95_ms']:>10.3f}{row['mean_ms']:>10.3f}")
    verdict = "within" if within_target else "ABOVE"
    print(f"\ngateway overhead: p50 {overhead_p50:.3f} ms, p95 {overhead_p95:.3f} ms "
          f"(target <= {TARGET_P95_OVERHEAD_MS:.0f} ms at p95) — {verdict} target")

    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"report written to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
