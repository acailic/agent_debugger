"""Auto-patch package for zero-instrumentation LLM tracing.

At import time this module reads the following environment variables and,
when ``PEAKY_PEEK_AUTO_PATCH`` is set, automatically activates patching:

``PEAKY_PEEK_AUTO_PATCH``
    Set to ``"all"`` to patch every available adapter, or a comma-separated
    list of adapter names to patch only those (e.g. ``"openai,anthropic"``).

``PEAKY_PEEK_SERVER_URL``
    Base URL of the Peaky Peek collector.  Defaults to
    ``"http://localhost:8000"``.

``PEAKY_PEEK_CAPTURE_CONTENT``
    Set to ``"true"`` to capture full message/response content.  Defaults to
    ``"false"`` for privacy.

Public API::

    from agent_debugger_sdk.auto_patch import activate, deactivate, PatchConfig

    activate()                          # uses env vars / defaults
    activate(PatchConfig(...))          # explicit config
    deactivate()                        # undo all patching
"""

from __future__ import annotations

import logging
import os

from agent_debugger_sdk.auto_patch._transport import reset_session
from agent_debugger_sdk.auto_patch.registry import PatchConfig, PatchRegistry, get_registry

logger = logging.getLogger("agent_debugger.auto_patch")

__all__ = ["PatchConfig", "activate", "deactivate"]

# ---------------------------------------------------------------------------
# Adapter catalogue — add new adapters here as they are implemented.
# Adapters are never auto-discovered; they must be explicitly listed.
# ---------------------------------------------------------------------------
_ADAPTER_NAMES: list[str] = [
    "openai",
    "openai-agents",
    "anthropic",
    "langchain",
    "langgraph",
    "pydanticai",
    "crewai",
    "autogen",
    "llamaindex",
]


def _build_config_from_env() -> PatchConfig:
    """Construct a PatchConfig from environment variables."""
    server_url = os.environ.get("PEAKY_PEEK_SERVER_URL", "http://localhost:8000")
    capture_raw = os.environ.get("PEAKY_PEEK_CAPTURE_CONTENT", "false").strip().lower()
    capture_content = capture_raw == "true"
    agent_name = os.environ.get("PEAKY_PEEK_AGENT_NAME", "auto-patched-agent")
    return PatchConfig(server_url=server_url, capture_content=capture_content, agent_name=agent_name)


def _load_adapters(registry: PatchRegistry) -> None:
    """Import and register all known adapters into *registry*.

    Adapters are imported lazily here (not at module top-level) so that
    missing optional dependencies only raise an error if that adapter is
    actually requested, not on every import.

    Each adapter is registered at most once per process; subsequent calls to
    :func:`activate` will not add duplicate entries to the registry because
    :meth:`PatchRegistry.apply` is idempotent in terms of re-patching
    (it calls :meth:`PatchRegistry.unapply` first).
    """
    # Guard against re-registration on repeated activate() calls.
    existing_names = {a.name for a in registry._adapters}

    from agent_debugger_sdk.auto_patch.adapters.anthropic_adapter import AnthropicAdapter
    from agent_debugger_sdk.auto_patch.adapters.autogen_adapter import AutoGenAdapter
    from agent_debugger_sdk.auto_patch.adapters.crewai_adapter import CrewAIAdapter
    from agent_debugger_sdk.auto_patch.adapters.langchain_adapter import LangChainAdapter
    from agent_debugger_sdk.auto_patch.adapters.langgraph_adapter import LangGraphAdapter
    from agent_debugger_sdk.auto_patch.adapters.llamaindex_adapter import LlamaIndexAdapter
    from agent_debugger_sdk.auto_patch.adapters.openai_adapter import OpenAIAdapter
    from agent_debugger_sdk.auto_patch.adapters.openai_agents_adapter import OpenAIAgentsAdapter
    from agent_debugger_sdk.auto_patch.adapters.pydanticai_adapter import PydanticAIAdapter

    if "openai" not in existing_names:
        registry.register(OpenAIAdapter())
    if "openai-agents" not in existing_names:
        registry.register(OpenAIAgentsAdapter())
    if "anthropic" not in existing_names:
        registry.register(AnthropicAdapter())
    if "langchain" not in existing_names:
        registry.register(LangChainAdapter())
    if "langgraph" not in existing_names:
        registry.register(LangGraphAdapter())
    if "pydanticai" not in existing_names:
        registry.register(PydanticAIAdapter())
    if "crewai" not in existing_names:
        registry.register(CrewAIAdapter())
    if "autogen" not in existing_names:
        registry.register(AutoGenAdapter())
    if "llamaindex" not in existing_names:
        registry.register(LlamaIndexAdapter())


def activate(config: PatchConfig | None = None) -> None:
    """Activate auto-patching with the given (or environment-derived) config.

    Can be called multiple times; subsequent calls will re-apply all adapters
    using the new config.  Existing patches are first removed via
    :func:`deactivate`.

    Args:
        config: Explicit :class:`PatchConfig`.  When ``None`` (default) the
                configuration is read from environment variables.
    """
    if config is None:
        config = _build_config_from_env()

    registry = get_registry()
    _load_adapters(registry)

    auto_patch_env = os.environ.get("PEAKY_PEEK_AUTO_PATCH", "")
    names: list[str] | None = None
    if auto_patch_env and auto_patch_env.lower() != "all":
        names = [n.strip() for n in auto_patch_env.split(",") if n.strip()]

    # Remove any previously applied patches before re-applying.
    registry.unapply()
    registry.apply(config, names=names)

    if registry.patched_names():
        patched = registry.patched_names()
        logger.info("Peaky Peek auto-patch active for: %s", patched)
    else:
        logger.debug("Peaky Peek auto-patch: no adapters were patched (none available or listed)")


def deactivate() -> None:
    """Remove all auto-patch hooks and restore original library behaviour."""
    get_registry().unapply()
    reset_session()
    logger.info("Peaky Peek auto-patch deactivated")


# ---------------------------------------------------------------------------
# Auto-activation on import
# ---------------------------------------------------------------------------
_auto_patch_env = os.environ.get("PEAKY_PEEK_AUTO_PATCH", "")
if _auto_patch_env:
    logger.info("Auto-patch activating on import via PEAKY_PEEK_AUTO_PATCH=%s", _auto_patch_env)
    activate()
