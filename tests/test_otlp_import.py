"""Tests for inbound OTLP/JSON import (W07 / G5)."""

from __future__ import annotations

import json

import httpx
import respx

from agent_debugger_sdk.core.events import EventType
from agent_debugger_sdk.telemetry.otlp import events_from_otlp, import_otlp_traces

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
ROOT_SPAN = "00f067aa0ba902b7"
CHAT_SPAN = "1111111111111111"
TOOL_SPAN = "2222222222222222"


def _attr(key: str, value) -> dict:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    return {"key": key, "value": {"stringValue": str(value)}}


def _span(span_id: str, name: str, attributes: list[dict], *, parent: str | None = None,
          start_ns: str = "1700000000000000000", end_ns: str = "1700000000050000000") -> dict:
    span = {
        "traceId": TRACE_ID,
        "spanId": span_id,
        "name": name,
        "kind": 2,
        "startTimeUnixNano": start_ns,
        "endTimeUnixNano": end_ns,
        "attributes": attributes,
        "status": {"code": 0},
    }
    if parent:
        span["parentSpanId"] = parent
    return span


def _payload(trace_id: str = TRACE_ID) -> dict:
    spans = [
        _span(ROOT_SPAN, "invoke_agent claims", [
            _attr("gen_ai.operation.name", "invoke_agent"),
            _attr("gen_ai.agent.name", "claims-agent"),
        ]),
        _span(CHAT_SPAN, "chat gpt-5", [
            _attr("gen_ai.operation.name", "chat"),
            _attr("gen_ai.request.model", "gpt-5"),
            _attr("gen_ai.usage.input_tokens", 10),
            _attr("gen_ai.usage.output_tokens", 5),
        ], parent=ROOT_SPAN),
        _span(TOOL_SPAN, "execute_tool update_claim", [
            _attr("gen_ai.operation.name", "execute_tool"),
            _attr("gen_ai.tool.name", "update_claim"),
        ], parent=CHAT_SPAN),
    ]
    for span in spans:
        span["traceId"] = trace_id
    return {
        "resourceSpans": [{
            "resource": {"attributes": [_attr("service.name", "claims-svc")]},
            "scopeSpans": [{"scope": {"name": "openai-agents"}, "spans": spans}],
        }],
    }


class TestEventsFromOtlp:
    def test_one_event_per_span_with_mapped_types(self) -> None:
        events = events_from_otlp(_payload())
        assert [e.event_type for e in events] == [
            EventType.AGENT_TURN,
            EventType.LLM_REQUEST,
            EventType.TOOL_CALL,
        ]

    def test_source_ids_preserved(self) -> None:
        events = events_from_otlp(_payload())
        assert [e.id for e in events] == [ROOT_SPAN, CHAT_SPAN, TOOL_SPAN]
        assert {e.session_id for e in events} == {TRACE_ID}
        assert events[1].parent_id == ROOT_SPAN
        assert events[0].parent_id is None

    def test_provenance_metadata(self) -> None:
        root = events_from_otlp(_payload())[0]
        assert root.metadata["source"] == "otel-import"
        assert root.metadata["imported"] is True
        assert root.metadata["otel.trace_id"] == TRACE_ID
        assert root.metadata["otel.span_id"] == ROOT_SPAN
        assert root.metadata["otel.scope"] == "openai-agents"
        assert root.metadata["otel.service_name"] == "claims-svc"

    def test_llm_and_tool_fields_lifted(self) -> None:
        chat, = [e for e in events_from_otlp(_payload()) if e.event_type == EventType.LLM_REQUEST]
        assert chat.data["model"] == "gpt-5"
        assert chat.data["input_tokens"] == 10
        assert chat.data["output_tokens"] == 5
        assert chat.data["duration_ms"] == 50.0
        tool, = [e for e in events_from_otlp(_payload()) if e.event_type == EventType.TOOL_CALL]
        assert tool.data["tool_name"] == "update_claim"

    def test_timestamp_from_span_start(self) -> None:
        root = events_from_otlp(_payload())[0]
        assert root.timestamp.isoformat() == "2023-11-14T22:13:20+00:00"

    def test_unknown_operation_falls_back_to_agent_turn(self) -> None:
        payload = {
            "resourceSpans": [{
                "scopeSpans": [{
                    "scope": {"name": "x"},
                    "spans": [_span("3333333333333333", "mystery work", [])],
                }],
            }],
        }
        event, = events_from_otlp(payload)
        assert event.event_type == EventType.AGENT_TURN
        assert event.metadata["otel.span_id"] == "3333333333333333"

    def test_span_without_ids_is_skipped(self) -> None:
        payload = {"resourceSpans": [{"scopeSpans": [{"spans": [{"name": "no ids"}]}]}]}
        assert events_from_otlp(payload) == []


class TestImportOtlpTraces:
    def test_creates_one_session_per_trace_and_remaps_events(self, respx_mock) -> None:
        sessions = respx.post("http://test.local/api/sessions").mock(
            side_effect=[
                httpx.Response(201, json={"id": "sess-a"}),
                httpx.Response(201, json={"id": "sess-b"}),
            ]
        )
        traces = respx.post("http://test.local/api/traces").mock(
            return_value=httpx.Response(202, json={})
        )

        second_trace = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        payload = _payload()
        payload["resourceSpans"].append(_payload(second_trace)["resourceSpans"][0])

        result = import_otlp_traces(payload, endpoint="http://test.local")

        assert result.traces_seen == 2
        assert result.events_sent == 6
        assert result.events_failed == 0
        assert result.sessions == {TRACE_ID: "sess-a", second_trace: "sess-b"}
        assert sessions.call_count == 2
        sent_session_ids = {
            json.loads(call.request.content)["session_id"] for call in traces.calls
        }
        assert sent_session_ids == {"sess-a", "sess-b"}
        assert traces.call_count == 6

    def test_delivery_failures_are_counted_not_swallowed(self, respx_mock) -> None:
        respx.post("http://test.local/api/sessions").mock(
            return_value=httpx.Response(201, json={"id": "sess-a"})
        )
        respx.post("http://test.local/api/traces").mock(
            return_value=httpx.Response(500, json={"detail": "boom"})
        )

        result = import_otlp_traces(_payload(), endpoint="http://test.local")

        assert result.events_sent == 0
        assert result.events_failed == 3
