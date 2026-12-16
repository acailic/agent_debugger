"""Tests for LangGraphAdapter (stubbed ``langgraph`` modules).

``langgraph`` is not installed in this environment, so the modules are
injected via ``sys.modules`` — same pattern as the CrewAI/Agents tests. The
real-package patch/invoke check lives in ``tests/adapters/test_langgraph_real.py``.
"""

from __future__ import annotations

import asyncio
import sys
import types
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import agent_debugger_sdk.auto_patch._transport as transport_module
from agent_debugger_sdk.auto_patch.adapters.langgraph_adapter import LangGraphAdapter
from agent_debugger_sdk.auto_patch.registry import PatchConfig

_FLUSH_TIMEOUT = 2.0


def _build_fake_langgraph() -> dict[str, types.ModuleType]:
    langgraph = types.ModuleType("langgraph")
    pregel = types.ModuleType("langgraph.pregel")

    class FakePregel:
        def invoke(self, input_data: Any, config: Any = None, **kwargs: Any) -> dict:
            return {"result": "sync"}

        async def ainvoke(self, input_data: Any, config: Any = None, **kwargs: Any) -> dict:
            return {"result": "async"}

        def stream(self, input_data: Any, config: Any = None, **kwargs: Any):
            yield {"result": "stream"}

    pregel.Pregel = FakePregel  # type: ignore[attr-defined]
    langgraph.pregel = pregel  # type: ignore[attr-defined]
    return {"langgraph": langgraph, "langgraph.pregel": pregel}


def _flush(adapter: LangGraphAdapter) -> None:
    assert adapter._transport is not None
    transport = adapter._transport
    transport._queue.put(transport_module._SENTINEL)
    transport._thread.join(timeout=_FLUSH_TIMEOUT)


def _get_trace_events(mock_httpx: MagicMock) -> list[dict]:
    events = []
    for call in mock_httpx.post.call_args_list:
        url = call.args[0] if call.args else call.kwargs.get("url", "")
        if "/api/traces" in str(url):
            payload = call.kwargs.get("json") or (call.args[1] if len(call.args) > 1 else None)
            if isinstance(payload, dict):
                events.append(payload)
    return events


@pytest.fixture(autouse=True)
def reset_session():
    original = transport_module._session_state._id
    yield
    transport_module._session_state._id = original


@pytest.fixture()
def mock_httpx():
    with patch("httpx.Client") as mock_cls:
        mock_client = MagicMock()
        mock_cls.return_value = mock_client
        mock_client.get.side_effect = Exception("no server")
        mock_response = MagicMock()
        mock_response.json.return_value = {"id": "session-langgraph-test"}
        mock_response.raise_for_status.return_value = None
        mock_client.post.return_value = mock_response
        yield mock_client


@pytest.fixture()
def fake_langgraph(mock_httpx):
    modules = _build_fake_langgraph()
    with patch.dict(sys.modules, modules):
        yield modules


def _patch_adapter() -> LangGraphAdapter:
    adapter = LangGraphAdapter()
    adapter.patch(PatchConfig(server_url="http://localhost:9999"))
    return adapter


class TestIsAvailable:
    def test_returns_false_when_langgraph_absent(self) -> None:
        with patch.dict(sys.modules, {"langgraph": None}):
            assert LangGraphAdapter().is_available() is False

    def test_returns_true_when_present(self, fake_langgraph) -> None:
        assert LangGraphAdapter().is_available() is True


class TestPatchUnpatch:
    def test_patch_wraps_invoke_and_ainvoke(self, fake_langgraph) -> None:
        pregel = fake_langgraph["langgraph.pregel"]
        original_invoke, original_ainvoke = pregel.Pregel.invoke, pregel.Pregel.ainvoke

        adapter = _patch_adapter()
        assert pregel.Pregel.invoke is not original_invoke
        assert pregel.Pregel.ainvoke is not original_ainvoke
        adapter.unpatch()

    def test_unpatch_restores_originals(self, fake_langgraph) -> None:
        pregel = fake_langgraph["langgraph.pregel"]
        original_invoke = pregel.Pregel.invoke

        adapter = _patch_adapter()
        adapter.unpatch()

        assert pregel.Pregel.invoke is original_invoke
        assert pregel.Pregel().invoke({"x": 1}) == {"result": "sync"}

    def test_unpatch_without_patch_is_noop(self) -> None:
        LangGraphAdapter().unpatch()

    def test_double_patch_is_guarded(self, fake_langgraph) -> None:
        pregel = fake_langgraph["langgraph.pregel"]
        adapter = _patch_adapter()
        first = pregel.Pregel.invoke
        adapter.patch(PatchConfig(server_url="http://localhost:9999"))
        assert pregel.Pregel.invoke is first
        adapter.unpatch()

    def test_stream_is_passed_through(self, fake_langgraph) -> None:
        pregel = fake_langgraph["langgraph.pregel"]
        original_stream = pregel.Pregel.stream
        adapter = _patch_adapter()
        assert pregel.Pregel.stream is original_stream
        adapter.unpatch()


class TestEventEmission:
    def test_sync_invoke_emits_start_and_end(self, fake_langgraph, mock_httpx) -> None:
        adapter = _patch_adapter()
        graph = fake_langgraph["langgraph.pregel"].Pregel()

        assert graph.invoke({"x": 1}) == {"result": "sync"}

        _flush(adapter)
        sent = _get_trace_events(mock_httpx)
        types_ = [event["event_type"] for event in sent]
        assert "agent_start" in types_
        assert "agent_end" in types_
        start = next(event for event in sent if event["event_type"] == "agent_start")
        assert start["name"] == "langgraph.invoke"
        adapter.unpatch()

    def test_async_ainvoke_emits_start_and_end(self, fake_langgraph, mock_httpx) -> None:
        adapter = _patch_adapter()
        graph = fake_langgraph["langgraph.pregel"].Pregel()

        assert asyncio.run(graph.ainvoke({"x": 1})) == {"result": "async"}

        _flush(adapter)
        types_ = [event["event_type"] for event in _get_trace_events(mock_httpx)]
        assert "agent_start" in types_
        assert "agent_end" in types_
        adapter.unpatch()

    def test_error_emits_event_and_reraises(self, fake_langgraph, mock_httpx) -> None:
        adapter = _patch_adapter()
        saved = adapter._original_invoke
        adapter._original_invoke = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("graph failed"))
        try:
            graph = fake_langgraph["langgraph.pregel"].Pregel()
            with pytest.raises(RuntimeError, match="graph failed"):
                graph.invoke({"x": 1})

            _flush(adapter)
            types_ = [event["event_type"] for event in _get_trace_events(mock_httpx)]
            assert "error" in types_
        finally:
            adapter._original_invoke = saved
            adapter.unpatch()

    def test_server_unreachable_does_not_raise(self, fake_langgraph, mock_httpx) -> None:
        mock_httpx.post.side_effect = Exception("connection refused")
        adapter = _patch_adapter()
        graph = fake_langgraph["langgraph.pregel"].Pregel()
        assert graph.invoke({"x": 1}) == {"result": "sync"}
        adapter.unpatch()
