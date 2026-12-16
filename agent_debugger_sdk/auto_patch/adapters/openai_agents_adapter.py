"""Auto-patch adapter for the OpenAI Agents SDK.

Wraps ``agents.Runner.run`` (async) and ``agents.Runner.run_sync`` at the
class level so that every agent run emits ``agent_start`` / ``agent_end``
(or ``error``) trace events without user-code changes.

Both classmethods delegate to an ``AgentRunner`` instance internally
(``DEFAULT_AGENT_RUNNER``), never to each other, so wrapping both cannot
double-emit. ``Runner.run_streamed`` is passed through unchanged: it returns
immediately with a streaming result whose consumption happens outside the
call, mirroring the streaming pass-through policy of the OpenAI adapter.

Usage
-----

Activate via environment variable:

.. code-block:: bash

    export PEAKY_PEEK_AUTO_PATCH="openai-agents"   # or "all"
    export PEAKY_PEEK_SERVER_URL="http://localhost:8000"
    python your_agent_script.py

OpenAI Agents-specific notes:

* The starting agent's ``name`` prefixes the event names
  (``triage.run`` / ``triage.run.end``), so the agent's identity is visible
  in the timeline without extra metadata.
* Underlying model calls are traced by the ``openai`` adapter when both are
  active (``PEAKY_PEEK_AUTO_PATCH=openai,openai-agents``); this adapter adds
  the run-level spans.
"""

from __future__ import annotations

import logging
from typing import Any

from agent_debugger_sdk.auto_patch._transport import SyncTransport, get_or_create_session
from agent_debugger_sdk.auto_patch.registry import AgentAdapterMixin, BaseAdapter, PatchConfig

logger = logging.getLogger("agent_debugger.auto_patch")


def _agent_name(starting_agent: Any) -> str:
    name = getattr(starting_agent, "name", None)
    return name if isinstance(name, str) and name else "agent"


class OpenAIAgentsAdapter(BaseAdapter, AgentAdapterMixin):
    """Auto-patch adapter for the ``agents`` package (OpenAI Agents SDK)."""

    name = "openai-agents"

    def __init__(self) -> None:
        self._original_run: Any = None
        self._original_run_sync: Any = None
        self._transport: SyncTransport | None = None
        self._config: PatchConfig | None = None
        self._session_id: str | None = None

    def is_available(self) -> bool:
        """Return True if the ``agents`` package is importable."""
        try:
            import agents  # noqa: F401

            return True
        except ImportError:
            return False

    def patch(self, config: PatchConfig) -> None:
        """Monkey-patch ``agents.Runner.run`` and ``Runner.run_sync``."""
        import agents  # noqa: PLC0415

        if self._check_double_patch(agents.Runner.run):
            return

        self._config = config
        self._transport = SyncTransport(config.server_url)
        self._session_id = get_or_create_session(self._transport, config.agent_name, self.name)

        self._original_run = agents.Runner.run
        self._original_run_sync = agents.Runner.run_sync

        adapter = self

        async def traced_run(_cls, starting_agent, input, *args, **kwargs):
            name = _agent_name(starting_agent)
            return await adapter._wrap_async_call(
                lambda: adapter._original_run(starting_agent, input, *args, **kwargs),
                start_name=f"{name}.run",
                end_name=f"{name}.run.end",
                error_name=f"{name}.run.error",
            )

        def traced_run_sync(_cls, starting_agent, input, *args, **kwargs):
            name = _agent_name(starting_agent)
            return adapter._wrap_sync_call(
                lambda: adapter._original_run_sync(starting_agent, input, *args, **kwargs),
                start_name=f"{name}.run",
                end_name=f"{name}.run.end",
                error_name=f"{name}.run.error",
            )

        traced_run._peaky_peek_patched = True  # type: ignore[attr-defined]
        traced_run_sync._peaky_peek_patched = True  # type: ignore[attr-defined]

        agents.Runner.run = classmethod(traced_run)  # type: ignore[method-assign]
        agents.Runner.run_sync = classmethod(traced_run_sync)  # type: ignore[method-assign]
        logger.debug("OpenAIAgentsAdapter: patched Runner.run and Runner.run_sync")

    def unpatch(self) -> None:
        """Restore the original ``Runner.run`` and ``Runner.run_sync`` classmethods."""
        if self._original_run is None:
            return

        try:
            import agents  # noqa: PLC0415

            agents.Runner.run = classmethod(self._original_run.__func__)  # type: ignore[method-assign]
            agents.Runner.run_sync = classmethod(self._original_run_sync.__func__)  # type: ignore[method-assign]
            self._original_run = None
            self._original_run_sync = None
            logger.debug("OpenAIAgentsAdapter: restored original Runner methods")
        except Exception:
            logger.warning("OpenAIAgentsAdapter: failed to restore Runner methods", exc_info=True)
        finally:
            self._shutdown_transport()
