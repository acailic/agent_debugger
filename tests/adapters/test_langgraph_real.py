"""Real LangGraphAdapter patch/invoke against the installed ``langgraph`` package.

Guarded per-framework: skips where ``langgraph`` is absent (local minimal
venvs). CI installs it. A trivial two-node graph is compiled and invoked —
no model calls, no network beyond the mocked collector transport.
"""

from __future__ import annotations

from typing import TypedDict
from unittest.mock import MagicMock, patch

import pytest

try:  # pragma: no cover - exercised only when langgraph is installed
    from langgraph.graph import END, START, StateGraph
    from langgraph.pregel import Pregel

    LANGGRAPH_INSTALLED = True
except ImportError:  # pragma: no cover - exercised without langgraph
    LANGGRAPH_INSTALLED = False

pytestmark = pytest.mark.skipif(
    not LANGGRAPH_INSTALLED, reason="langgraph is not installed"
)


@pytest.fixture()
def mock_httpx():
    with patch("httpx.Client") as mock_cls:
        mock_client = MagicMock()
        mock_cls.return_value = mock_client
        mock_client.get.side_effect = Exception("no server")
        mock_response = MagicMock()
        mock_response.json.return_value = {"id": "session-langgraph-real"}
        mock_response.raise_for_status.return_value = None
        mock_client.post.return_value = mock_response
        yield mock_client


def _events(mock_httpx: MagicMock) -> list[dict]:
    events = []
    for call in mock_httpx.post.call_args_list:
        url = call.args[0] if call.args else call.kwargs.get("url", "")
        if "/api/traces" in str(url):
            payload = call.kwargs.get("json") or (call.args[1] if len(call.args) > 1 else None)
            if isinstance(payload, dict):
                events.append(payload)
    return events


def _flush(adapter) -> None:
    import agent_debugger_sdk.auto_patch._transport as transport_module

    transport = adapter._transport
    assert transport is not None
    transport._queue.put(transport_module._SENTINEL)
    transport._thread.join(timeout=2.0)


def _compiled_graph():
    class State(TypedDict):
        value: int

    def increment(state: State) -> State:
        return {"value": state["value"] + 1}

    builder = StateGraph(State)
    builder.add_node("increment", increment)
    builder.add_edge(START, "increment")
    builder.add_edge("increment", END)
    return builder.compile()


def test_patch_restores_real_pregel_methods(mock_httpx) -> None:
    from agent_debugger_sdk.auto_patch.adapters.langgraph_adapter import LangGraphAdapter
    from agent_debugger_sdk.auto_patch.registry import PatchConfig

    original_invoke = Pregel.invoke
    original_ainvoke = Pregel.ainvoke

    adapter = LangGraphAdapter()
    adapter.patch(PatchConfig(server_url="http://localhost:9999"))
    try:
        assert Pregel.invoke is not original_invoke
        assert getattr(Pregel.invoke, "_peaky_peek_patched", False) is True
    finally:
        adapter.unpatch()

    assert Pregel.invoke is original_invoke
    assert Pregel.ainvoke is original_ainvoke


def test_real_graph_invoke_emits_run_events(mock_httpx) -> None:
    from agent_debugger_sdk.auto_patch.adapters.langgraph_adapter import LangGraphAdapter
    from agent_debugger_sdk.auto_patch.registry import PatchConfig

    adapter = LangGraphAdapter()
    adapter.patch(PatchConfig(server_url="http://localhost:9999"))
    try:
        result = _compiled_graph().invoke({"value": 1})
        assert result == {"value": 2}

        _flush(adapter)
        types_ = [event["event_type"] for event in _events(mock_httpx)]
        assert "agent_start" in types_
        assert "agent_end" in types_
    finally:
        adapter.unpatch()
