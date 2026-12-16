"""Tests for OpenAIAgentsAdapter.

``agents`` (the OpenAI Agents SDK) is not installed in this environment, so
all tests stub the module via ``sys.modules`` — the same pattern as the
CrewAI adapter tests. Only the public ``Runner`` classmethods are exercised;
that is the entire contract the adapter touches.
"""

from __future__ import annotations

import asyncio
import sys
import types
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import agent_debugger_sdk.auto_patch._transport as transport_module
from agent_debugger_sdk.auto_patch.adapters.openai_agents_adapter import OpenAIAgentsAdapter
from agent_debugger_sdk.auto_patch.registry import PatchConfig

_FLUSH_TIMEOUT = 2.0


def _build_fake_agents() -> types.ModuleType:
    fake_agents = types.ModuleType("agents")

    class FakeAgent:
        name = "triage"

    class FakeRunner:
        @classmethod
        def run_sync(cls, starting_agent: Any, input: Any, **kwargs: Any) -> str:
            return "sync_result"

        @classmethod
        async def run(cls, starting_agent: Any, input: Any, **kwargs: Any) -> str:
            return "async_result"

        @classmethod
        def run_streamed(cls, starting_agent: Any, input: Any, **kwargs: Any) -> str:
            return "streamed_result"

    fake_agents.Agent = FakeAgent  # type: ignore[attr-defined]
    fake_agents.Runner = FakeRunner  # type: ignore[attr-defined]
    return fake_agents


def _flush(adapter: OpenAIAgentsAdapter) -> None:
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
        mock_response.json.return_value = {"id": "session-agents-test"}
        mock_response.raise_for_status.return_value = None
        mock_client.post.return_value = mock_response
        yield mock_client


@pytest.fixture()
def fake_agents(mock_httpx):
    mod = _build_fake_agents()
    with patch.dict(sys.modules, {"agents": mod}):
        yield mod


def _patch_adapter() -> OpenAIAgentsAdapter:
    adapter = OpenAIAgentsAdapter()
    adapter.patch(PatchConfig(server_url="http://localhost:9999"))
    return adapter


class TestIsAvailable:
    def test_returns_false_when_agents_absent(self) -> None:
        with patch.dict(sys.modules, {"agents": None}):
            assert OpenAIAgentsAdapter().is_available() is False

    def test_returns_true_when_agents_present(self, fake_agents) -> None:
        assert OpenAIAgentsAdapter().is_available() is True


class TestPatchUnpatch:
    def test_patch_wraps_run_and_run_sync(self, fake_agents) -> None:
        original_run = fake_agents.Runner.run
        original_run_sync = fake_agents.Runner.run_sync

        adapter = _patch_adapter()
        assert fake_agents.Runner.run is not original_run
        assert fake_agents.Runner.run_sync is not original_run_sync
        adapter.unpatch()

    def test_unpatch_restores_working_classmethods(self, fake_agents) -> None:
        adapter = _patch_adapter()
        adapter.unpatch()

        agent = fake_agents.Agent()
        assert fake_agents.Runner.run_sync(agent, "hi") == "sync_result"
        assert asyncio.run(fake_agents.Runner.run(agent, "hi")) == "async_result"

    def test_unpatch_without_patch_is_noop(self) -> None:
        OpenAIAgentsAdapter().unpatch()

    def test_double_patch_is_guarded(self, fake_agents) -> None:
        adapter = _patch_adapter()
        first_run = fake_agents.Runner.run.__func__
        adapter.patch(PatchConfig(server_url="http://localhost:9999"))
        assert fake_agents.Runner.run.__func__ is first_run
        adapter.unpatch()

    def test_run_streamed_is_passed_through(self, fake_agents) -> None:
        original_streamed = fake_agents.Runner.run_streamed.__func__
        adapter = _patch_adapter()
        assert fake_agents.Runner.run_streamed.__func__ is original_streamed
        adapter.unpatch()


class TestEventEmission:
    def test_run_sync_emits_start_and_end(self, fake_agents, mock_httpx) -> None:
        adapter = _patch_adapter()
        agent = fake_agents.Agent()

        assert fake_agents.Runner.run_sync(agent, "hi") == "sync_result"

        _flush(adapter)
        sent = _get_trace_events(mock_httpx)
        types_ = [event["event_type"] for event in sent]
        assert "agent_start" in types_
        assert "agent_end" in types_
        start = next(event for event in sent if event["event_type"] == "agent_start")
        assert start["name"] == "triage.run"
        adapter.unpatch()

    def test_run_emits_start_and_end(self, fake_agents, mock_httpx) -> None:
        adapter = _patch_adapter()
        agent = fake_agents.Agent()

        assert asyncio.run(fake_agents.Runner.run(agent, "hi")) == "async_result"

        _flush(adapter)
        types_ = [event["event_type"] for event in _get_trace_events(mock_httpx)]
        assert "agent_start" in types_
        assert "agent_end" in types_
        adapter.unpatch()

    def test_unnamed_agent_falls_back(self, fake_agents, mock_httpx) -> None:
        adapter = _patch_adapter()
        agent = fake_agents.Agent()
        agent.name = None

        fake_agents.Runner.run_sync(agent, "hi")

        _flush(adapter)
        start = next(event for event in _get_trace_events(mock_httpx) if event["event_type"] == "agent_start")
        assert start["name"] == "agent.run"
        adapter.unpatch()

    def test_error_emits_event_and_reraises(self, fake_agents, mock_httpx) -> None:
        adapter = _patch_adapter()
        saved = adapter._original_run_sync
        adapter._original_run_sync = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("run failed"))
        try:
            with pytest.raises(RuntimeError, match="run failed"):
                fake_agents.Runner.run_sync(fake_agents.Agent(), "hi")

            _flush(adapter)
            types_ = [event["event_type"] for event in _get_trace_events(mock_httpx)]
            assert "error" in types_
        finally:
            adapter._original_run_sync = saved
            adapter.unpatch()

    def test_server_unreachable_does_not_raise(self, fake_agents, mock_httpx) -> None:
        mock_httpx.post.side_effect = Exception("connection refused")
        adapter = _patch_adapter()
        assert fake_agents.Runner.run_sync(fake_agents.Agent(), "hi") == "sync_result"
        adapter.unpatch()
