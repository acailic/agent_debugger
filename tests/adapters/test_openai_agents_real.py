"""Real OpenAIAgentsAdapter patch/unpatch against the installed ``agents`` package.

Guarded per-framework like the other capability tests: skips where
``openai-agents`` is absent (e.g. a minimal local venv). The CI matrix installs
it so classmethod drift in the SDK is caught.

Behavioural event emission (start/end/error bodies) is covered by the
stubbed-module suite in ``tests/auto_patch/test_openai_agents_adapter.py``;
this file only asserts that the adapter can wrap and restore the real
``Runner`` classmethods.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

try:  # pragma: no cover - exercised only when openai-agents is installed
    import agents

    AGENTS_INSTALLED = True
except ImportError:  # pragma: no cover - exercised without openai-agents
    AGENTS_INSTALLED = False

pytestmark = pytest.mark.skipif(
    not AGENTS_INSTALLED, reason="openai-agents is not installed"
)


@pytest.fixture()
def mock_httpx():
    """Keep SyncTransport off the network when patch() creates a session."""
    with patch("httpx.Client") as mock_cls:
        mock_client = MagicMock()
        mock_cls.return_value = mock_client
        mock_client.get.side_effect = Exception("no server")
        yield mock_client


def test_patch_wraps_real_runner_classmethods(mock_httpx) -> None:
    from agent_debugger_sdk.auto_patch.adapters.openai_agents_adapter import OpenAIAgentsAdapter
    from agent_debugger_sdk.auto_patch.registry import PatchConfig

    original_run = agents.Runner.run.__func__
    original_run_sync = agents.Runner.run_sync.__func__

    adapter = OpenAIAgentsAdapter()
    adapter.patch(PatchConfig(server_url="http://localhost:9999"))
    try:
        assert agents.Runner.run.__func__ is not original_run
        assert agents.Runner.run_sync.__func__ is not original_run_sync
        assert getattr(agents.Runner.run.__func__, "_peaky_peek_patched", False) is True
    finally:
        adapter.unpatch()

    assert agents.Runner.run.__func__ is original_run
    assert agents.Runner.run_sync.__func__ is original_run_sync


def test_double_patch_against_real_runner_is_guarded(mock_httpx) -> None:
    from agent_debugger_sdk.auto_patch.adapters.openai_agents_adapter import OpenAIAgentsAdapter
    from agent_debugger_sdk.auto_patch.registry import PatchConfig

    adapter = OpenAIAgentsAdapter()
    adapter.patch(PatchConfig(server_url="http://localhost:9999"))
    try:
        first = agents.Runner.run.__func__
        adapter.patch(PatchConfig(server_url="http://localhost:9999"))
        assert agents.Runner.run.__func__ is first
    finally:
        adapter.unpatch()
