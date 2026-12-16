"""Inbound OpenTelemetry (OTLP/JSON) trace import — roadmap W07, gap G5.

Imports traces produced by *other* instrumentation (OpenTelemetry GenAI
semantic conventions, versionless because ``gen_ai.*`` is still unstable) into
Peaky Peek as **imported generic events**. The rules that keep this honest:

- One event per span. No synthetic start/end pairs and no fabricated ids:
  the event id is the span id, the session comes from a collector-created
  session per OTel trace, and the original trace/span ids are preserved as
  attributes (``otel.trace_id`` / ``otel.span_id``) so an imported row is
  always distinguishable from a natively captured one.
- Unknown or unversioned attributes are kept under ``data["attributes"]``
  verbatim; nothing is guessed beyond the documented mapping below.
- Span operation mapping (``gen_ai.operation.name``, falling back to the span
  name prefix):

  ==========================  ==================
  operation                   Peaky Peek event
  ==========================  ==================
  ``execute_tool``            ``tool_call``
  ``chat`` / ``text_completion`` / ``generate_content`` / ``embeddings``
                              ``llm_request``
  ``create_agent`` / ``invoke_agent``
                              ``agent_turn``
  anything else               ``agent_turn`` (generic imported span)
  ==========================  ==================

Usage::

    from agent_debugger_sdk.telemetry.otlp import import_otlp_traces

    result = import_otlp_traces(otlp_json_dict, endpoint="http://localhost:8000")
    print(result.sessions, result.events_sent)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

from agent_debugger_sdk.core.events import EventType, TraceEvent

logger = logging.getLogger(__name__)

IMPORT_SOURCE = "otel-import"

_MODEL_OPERATIONS = {"chat", "text_completion", "generate_content", "embeddings"}
_AGENT_OPERATIONS = {"create_agent", "invoke_agent"}


@dataclass
class OtlpImportResult:
    """Counters for one OTLP import run."""

    sessions: dict[str, str] = field(default_factory=dict)  # otel trace id -> session id
    events_sent: int = 0
    events_failed: int = 0
    traces_seen: int = 0


def _decode_attr_value(value: Any) -> Any:
    """Decode one OTLP JSON AttributeValue ({"stringValue": ...}, {"intValue": "3"}, ...)."""
    if not isinstance(value, dict):
        return value
    if "stringValue" in value:
        return value["stringValue"]
    if "intValue" in value:
        try:
            return int(value["intValue"])
        except (TypeError, ValueError):
            return value["intValue"]
    if "doubleValue" in value:
        return value["doubleValue"]
    if "boolValue" in value:
        return value["boolValue"]
    if "arrayValue" in value:
        return [_decode_attr_value(item) for item in value["arrayValue"].get("values", [])]
    return value


def _decode_attributes(raw: list[dict[str, Any]] | None) -> dict[str, Any]:
    attrs: dict[str, Any] = {}
    for item in raw or []:
        key = item.get("key")
        if isinstance(key, str):
            attrs[key] = _decode_attr_value(item.get("value"))
    return attrs


def _event_type_for(operation: str | None, span_name: str) -> EventType:
    if operation == "execute_tool":
        return EventType.TOOL_CALL
    if operation in _MODEL_OPERATIONS:
        return EventType.LLM_REQUEST
    if operation in _AGENT_OPERATIONS:
        return EventType.AGENT_TURN
    lowered = span_name.lower()
    if "tool" in lowered:
        return EventType.TOOL_CALL
    if any(token in lowered for token in ("chat", "completion", "llm")):
        return EventType.LLM_REQUEST
    return EventType.AGENT_TURN


def _timestamp(nanos: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(nanos) / 1e9, tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return datetime.now(timezone.utc)


def _iter_spans(payload: dict[str, Any]):
    """Yield (span, scope_name, service_name) for every span in an OTLP JSON export."""
    for resource_span in payload.get("resourceSpans", []) or []:
        service_name = (
            _decode_attributes(
                (resource_span.get("resource") or {}).get("attributes")
            ).get("service.name")
        )
        for scope_span in resource_span.get("scopeSpans", []) or []:
            scope_name = (scope_span.get("scope") or {}).get("name")
            for span in scope_span.get("spans", []) or []:
                yield span, scope_name, service_name


def events_from_otlp(payload: dict[str, Any]) -> list[TraceEvent]:
    """Convert an OTLP/JSON trace export into imported Peaky Peek events.

    The ``session_id`` on every event is the OTel **trace id**: a raw event is
    not yet bound to a collector session (see :func:`import_otlp_traces`,
    which creates one session per trace and remaps the ids).
    """
    events: list[TraceEvent] = []
    for span, scope_name, service_name in _iter_spans(payload):
        trace_id = str(span.get("traceId") or "")
        span_id = str(span.get("spanId") or "")
        if not trace_id or not span_id:
            logger.warning("otel import: skipping span without traceId/spanId")
            continue

        attributes = _decode_attributes(span.get("attributes"))
        operation = attributes.get("gen_ai.operation.name")
        span_name = str(span.get("name") or operation or "otel span")
        event_type = _event_type_for(operation if isinstance(operation, str) else None, span_name)

        data: dict[str, Any] = {"attributes": attributes}
        model = attributes.get("gen_ai.request.model") or attributes.get("gen_ai.response.model")
        if model is not None:
            data["model"] = model
        tool_name = attributes.get("gen_ai.tool.name")
        if tool_name is not None:
            data["tool_name"] = tool_name
        for token_key in ("gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens"):
            if token_key in attributes:
                data[token_key.rsplit(".", 1)[1]] = attributes[token_key]
        start_ns, end_ns = span.get("startTimeUnixNano"), span.get("endTimeUnixNano")
        if start_ns is not None and end_ns is not None:
            try:
                data["duration_ms"] = round((int(end_ns) - int(start_ns)) / 1e6, 3)
            except (TypeError, ValueError):
                pass

        metadata = {
            "source": IMPORT_SOURCE,
            "imported": True,
            "otel.trace_id": trace_id,
            "otel.span_id": span_id,
            "otel.span_kind": span.get("kind"),
            "otel.status_code": (span.get("status") or {}).get("code"),
            "otel.name": span_name,
        }
        if span.get("parentSpanId"):
            metadata["otel.parent_span_id"] = span["parentSpanId"]
        if scope_name:
            metadata["otel.scope"] = scope_name
        if service_name:
            metadata["otel.service_name"] = service_name
        if attributes.get("gen_ai.conversation.id"):
            metadata["otel.conversation_id"] = attributes["gen_ai.conversation.id"]

        events.append(
            TraceEvent(
                id=span_id,
                session_id=trace_id,
                parent_id=span.get("parentSpanId") or None,
                event_type=event_type,
                timestamp=_timestamp(start_ns),
                name=span_name,
                data=data,
                metadata=metadata,
            )
        )
    return events


def import_otlp_traces(
    payload: dict[str, Any],
    endpoint: str = "http://localhost:8000",
    *,
    api_key: str | None = None,
    agent_name_prefix: str = "otel-import",
    timeout: float = 10.0,
) -> OtlpImportResult:
    """Create one Peaky Peek session per OTel trace and post the imported events.

    Synchronous and fail-visible: HTTP errors are counted, not swallowed. The
    server-assigned session id is returned in ``result.sessions`` keyed by the
    original OTel trace id (which also stays on every event as
    ``metadata["otel.trace_id"]``).
    """
    events = events_from_otlp(payload)
    result = OtlpImportResult(traces_seen=len({event.session_id for event in events}))

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    base = endpoint.rstrip("/")
    with httpx.Client(base_url=base, headers=headers, timeout=timeout) as client:
        for event in events:
            trace_id = event.session_id
            session_id = result.sessions.get(trace_id)
            if session_id is None:
                service = event.metadata.get("otel.service_name") or agent_name_prefix
                response = client.post(
                    "/api/sessions",
                    json={
                        "agent_name": f"{agent_name_prefix}:{service}",
                        "framework": IMPORT_SOURCE,
                        "status": "completed",
                        "config": {"otel.trace_id": trace_id},
                        "tags": [IMPORT_SOURCE],
                    },
                )
                response.raise_for_status()
                session_id = response.json()["id"]
                result.sessions[trace_id] = session_id

            event.session_id = session_id
            try:
                response = client.post("/api/traces", json=event.to_dict())
                response.raise_for_status()
                result.events_sent += 1
            except httpx.HTTPError as exc:
                result.events_failed += 1
                logger.warning("otel import: failed to deliver event %s: %s", event.id, exc)

    logger.info(
        "otel import: %d trace(s), %d session(s), %d event(s) sent, %d failed",
        result.traces_seen,
        len(result.sessions),
        result.events_sent,
        result.events_failed,
    )
    return result
