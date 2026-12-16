"""Auto-patch adapter for LangGraph.

Wraps ``langgraph.pregel.Pregel.invoke`` and ``Pregel.ainvoke`` at the class
level (``CompiledStateGraph`` inherits both) so every compiled-graph run emits
``agent_start`` / ``agent_end`` (or ``error``) trace events without user-code
changes.

Scope notes:

* Graph-level runs only. Node-level detail comes from LangChain callbacks —
  pass the existing ``LangChainTracingHandler`` in the graph's ``config``
  callbacks to capture per-node chain events alongside these run spans.
* ``stream`` / ``astream`` are passed through unchanged: they return
  generators whose consumption happens after the call, mirroring the
  streaming policy of the OpenAI adapter.
"""

from __future__ import annotations

import logging
from typing import Any

from agent_debugger_sdk.auto_patch._transport import SyncTransport, get_or_create_session
from agent_debugger_sdk.auto_patch.registry import AgentAdapterMixin, BaseAdapter, PatchConfig

logger = logging.getLogger("agent_debugger.auto_patch")


def _graph_super() -> type:
    """The class that defines ``invoke``/``ainvoke`` for compiled graphs."""
    from langgraph.pregel import Pregel  # noqa: PLC0415

    return Pregel


class LangGraphAdapter(BaseAdapter, AgentAdapterMixin):
    """Auto-patch adapter for ``langgraph`` (compiled graphs / Pregel)."""

    name = "langgraph"

    def __init__(self) -> None:
        self._original_invoke: Any = None
        self._original_ainvoke: Any = None
        self._transport: SyncTransport | None = None
        self._config: PatchConfig | None = None
        self._session_id: str | None = None

    def is_available(self) -> bool:
        """Return True if ``langgraph`` is importable."""
        try:
            import langgraph  # noqa: F401

            return True
        except ImportError:
            return False

    def patch(self, config: PatchConfig) -> None:
        """Monkey-patch ``Pregel.invoke`` and ``Pregel.ainvoke``."""
        graph_super = _graph_super()

        if self._check_double_patch(graph_super.invoke):
            return

        self._config = config
        self._transport = SyncTransport(config.server_url)
        self._session_id = get_or_create_session(self._transport, config.agent_name, self.name)

        self._original_invoke = graph_super.invoke
        self._original_ainvoke = graph_super.ainvoke

        adapter = self

        def traced_invoke(self_graph, *args: Any, **kwargs: Any) -> Any:
            return adapter._wrap_sync_call(
                lambda: adapter._original_invoke(self_graph, *args, **kwargs),
                start_name="langgraph.invoke",
                end_name="langgraph.invoke.end",
                error_name="langgraph.invoke.error",
            )

        async def traced_ainvoke(self_graph, *args: Any, **kwargs: Any) -> Any:
            return await adapter._wrap_async_call(
                lambda: adapter._original_ainvoke(self_graph, *args, **kwargs),
                start_name="langgraph.ainvoke",
                end_name="langgraph.ainvoke.end",
                error_name="langgraph.ainvoke.error",
            )

        traced_invoke._peaky_peek_patched = True  # type: ignore[attr-defined]
        traced_ainvoke._peaky_peek_patched = True  # type: ignore[attr-defined]

        graph_super.invoke = traced_invoke  # type: ignore[method-assign]
        graph_super.ainvoke = traced_ainvoke  # type: ignore[method-assign]
        logger.debug("LangGraphAdapter: patched Pregel.invoke and Pregel.ainvoke")

    def unpatch(self) -> None:
        """Restore the original ``Pregel.invoke`` and ``Pregel.ainvoke`` methods."""
        if self._original_invoke is None:
            return

        try:
            graph_super = _graph_super()

            graph_super.invoke = self._original_invoke  # type: ignore[method-assign]
            graph_super.ainvoke = self._original_ainvoke  # type: ignore[method-assign]
            self._original_invoke = None
            self._original_ainvoke = None
            logger.debug("LangGraphAdapter: restored original Pregel methods")
        except Exception:
            logger.warning("LangGraphAdapter: failed to restore Pregel methods", exc_info=True)
        finally:
            self._shutdown_transport()
