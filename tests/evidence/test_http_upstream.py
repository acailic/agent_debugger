"""Streamable-HTTP upstream tests (gap G1).

A threaded fake MCP server speaks JSON-RPC over HTTP; the transport and the
full gateway wiring are exercised against it. Stdio behaviour is covered by
the existing suite and must stay unchanged.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from pydantic import ValidationError

from evidence.gateway.config import GatewayConfig
from evidence.gateway.proxy import GATEWAY_DENIED
from evidence.gateway.rpc import HttpUpstream, UpstreamLost
from evidence.gateway.runtime import build_runtime, write_launcher_example
from evidence.schema import MCP_PROTOCOL_VERSION, EventType, input_schema_hash

CLAIM_SCHEMA = {
    "type": "object",
    "properties": {
        "claim_id": {"type": "string"},
        "status": {"type": "string"},
        "idempotency_key": {"type": "string"},
    },
    "required": ["claim_id", "status"],
}

TOOLS = [{"name": "update_claim_status", "inputSchema": CLAIM_SCHEMA}]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args) -> None:  # silence test output
        pass

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        server: "FakeMcpHttpServer" = self.server  # type: ignore[assignment]
        length = int(self.headers.get("content-length") or 0)
        message = json.loads(self.rfile.read(length) or b"{}")
        server.requests.append(
            {
                "message": message,
                "headers": {key.lower(): value for key, value in self.headers.items()},
            }
        )
        method = message.get("method")

        if method == "notifications/initialized":
            self.send_response(202)
            self.send_header("content-length", "0")
            self.end_headers()
            return
        if server.mode == "slow":
            time.sleep(0.5)
        if server.mode == "http500":
            body = b"boom"
            self.send_response(500)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if method == "initialize":
            self._send_json(
                {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "result": {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "serverInfo": {"name": "fake-http-mcp"},
                    },
                },
                extra_headers={"Mcp-Session-Id": "sess-http-1"},
            )
        elif method == "tools/list":
            self._send_json({"jsonrpc": "2.0", "id": message["id"], "result": {"tools": TOOLS}})
        elif method == "tools/call":
            self._send_json(
                {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "result": {"outcomeCode": "applied", "content": [{"type": "text", "text": "ok"}]},
                }
            )
        else:
            self._send_json(
                {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "nope"}}
            )

    def _send_json(self, payload: dict, extra_headers: dict | None = None) -> None:
        server: "FakeMcpHttpServer" = self.server  # type: ignore[assignment]
        if server.mode == "sse" and payload.get("id") is not None:
            body = b"event: message\ndata: " + json.dumps(payload).encode() + b"\n\n"
            content_type = "text/event-stream"
        else:
            body = json.dumps(payload).encode()
            content_type = "application/json"
        self.send_response(200)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(body)))
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)


class FakeMcpHttpServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests: list[dict] = []
        self.mode = "json"


@pytest.fixture()
def http_mcp():
    server = FakeMcpHttpServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _url(server: FakeMcpHttpServer) -> str:
    return f"http://127.0.0.1:{server.server_port}/mcp"


class TestHttpUpstream:
    def test_initialize_and_session_header_propagation(self, http_mcp) -> None:
        upstream = HttpUpstream(_url(http_mcp), timeout_s=2.0)
        try:
            result = upstream.initialize({"name": "tests", "version": "0"})
            assert result["protocolVersion"] == MCP_PROTOCOL_VERSION

            upstream.request("tools/list", {})
        finally:
            upstream.close()

        init_request, tools_request = http_mcp.requests[0], http_mcp.requests[1]
        assert init_request["headers"]["mcp-protocol-version"] == MCP_PROTOCOL_VERSION
        assert "text/event-stream" in init_request["headers"]["accept"]
        assert tools_request["headers"]["mcp-session-id"] == "sess-http-1"

    def test_json_and_sse_responses_parse(self, http_mcp) -> None:
        upstream = HttpUpstream(_url(http_mcp), timeout_s=2.0)
        try:
            upstream.initialize({"name": "tests", "version": "0"})
            listed = upstream.request("tools/list", {})
            assert listed["result"]["tools"][0]["name"] == "update_claim_status"

            http_mcp.mode = "sse"
            called = upstream.request("tools/call", {"name": "update_claim_status", "arguments": {}})
            assert called["result"]["outcomeCode"] == "applied"
        finally:
            upstream.close()

    def test_timeout_raises_upstream_lost(self, http_mcp) -> None:
        http_mcp.mode = "slow"
        upstream = HttpUpstream(_url(http_mcp), timeout_s=0.1)
        try:
            with pytest.raises(UpstreamLost):
                upstream.request("tools/list", {})
        finally:
            upstream.close()

    def test_http_error_raises_upstream_lost(self, http_mcp) -> None:
        http_mcp.mode = "http500"
        upstream = HttpUpstream(_url(http_mcp), timeout_s=2.0)
        try:
            with pytest.raises(UpstreamLost):
                upstream.request("tools/list", {})
        finally:
            upstream.close()

    def test_notification_is_accepted(self, http_mcp) -> None:
        upstream = HttpUpstream(_url(http_mcp), timeout_s=2.0)
        try:
            upstream.notify("notifications/initialized", {})
        finally:
            upstream.close()
        assert http_mcp.requests[0]["message"]["method"] == "notifications/initialized"

    def test_closed_client_rejects_requests(self, http_mcp) -> None:
        upstream = HttpUpstream(_url(http_mcp), timeout_s=2.0)
        upstream.close()
        with pytest.raises(UpstreamLost):
            upstream.request("tools/list", {})


class TestConfigValidation:
    def _base(self, **overrides) -> dict:
        values = {
            "gateway_id": "gw-http",
            "principal": "svc-claims",
            "policy_version": "p1",
            "config_version": "c1",
            "bindings": [],
        }
        values.update(overrides)
        return values

    def test_requires_exactly_one_upstream(self) -> None:
        with pytest.raises(ValidationError):
            GatewayConfig(**self._base())
        with pytest.raises(ValidationError):
            GatewayConfig(
                **self._base(
                    upstream_command=["true"],
                    upstream={"transport": "http", "url": "https://mcp.example/mcp"},
                )
            )

    def test_rejects_non_http_url(self) -> None:
        with pytest.raises(ValidationError):
            GatewayConfig(**self._base(upstream={"transport": "http", "url": "ftp://nope"}))

    def test_launcher_roundtrip_omits_absent_transport(self, tmp_path: Path) -> None:
        config = GatewayConfig(
            **self._base(upstream={"transport": "http", "url": "https://mcp.example/mcp"})
        )
        path = write_launcher_example(tmp_path / "gw.json", config, runtime={})
        document = json.loads(path.read_text(encoding="utf-8"))
        assert "upstream_command" not in document
        assert document["upstream"]["url"] == "https://mcp.example/mcp"

    def test_missing_bearer_token_env_refuses_startup(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.delenv("G1_PILOT_TOKEN", raising=False)
        launcher = {
            "gateway_id": "gw-http",
            "principal": "svc-claims",
            "policy_version": "p1",
            "config_version": "c1",
            "bindings": [],
            "upstream": {
                "transport": "http",
                "url": "https://mcp.example/mcp",
                "auth": {"type": "bearer", "token_env": "G1_PILOT_TOKEN"},
            },
        }
        path = tmp_path / "gw.json"
        path.write_text(json.dumps(launcher), encoding="utf-8")
        with pytest.raises(ValueError, match="G1_PILOT_TOKEN"):
            build_runtime(path)


class TestGatewayOverHttp:
    def test_allow_and_deny_through_http_upstream(self, http_mcp, tmp_path: Path) -> None:
        launcher = {
            "gateway_id": "gw-http",
            "principal": "svc-claims",
            "policy_version": "p1",
            "config_version": "c1",
            "bindings": [
                {
                    "tool_name": "update_claim_status",
                    "input_schema_hash": input_schema_hash(CLAIM_SCHEMA),
                    "approved_server": "fake-http-mcp",
                    "config_version": "c1",
                }
            ],
            "upstream": {"transport": "http", "url": _url(http_mcp)},
            "idempotency_argument_name": "idempotency_key",
        }
        path = tmp_path / "gw.json"
        path.write_text(json.dumps(launcher), encoding="utf-8")

        runtime = build_runtime(path)
        try:
            assert isinstance(runtime.upstream, HttpUpstream)

            allowed = runtime.gateway.handle_message(json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "update_claim_status",
                           "arguments": {"claim_id": "CLM-1", "status": "approved"}},
            }))
            assert allowed["result"]["outcomeCode"] == "applied"

            denied = runtime.gateway.handle_message(json.dumps({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "delete_everything", "arguments": {}},
            }))
            assert denied["error"]["code"] == GATEWAY_DENIED

            execution_id = runtime.gateway.execution_id
            assert execution_id is not None
            events = list(runtime.sink.events(execution_id))
            types_ = [record.event.type for record in events]
            assert EventType.DECISION_RECORDED in types_
            assert EventType.OUTCOME_RECORDED in types_
        finally:
            runtime.close()

        # The forwarded call carried the injected idempotency key.
        forwarded = [
            request["message"] for request in http_mcp.requests
            if request["message"].get("method") == "tools/call"
        ]
        assert forwarded and forwarded[0]["params"]["arguments"]["idempotency_key"]
