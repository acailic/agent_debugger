"""Declarative configuration of one evidence gateway instance.

The demo (and the orchestrator wiring) drives the gateway from a JSON
file: ``GatewayConfig.from_json_file(path)``.  Unknown fields are
rejected so a stale or hand-edited config cannot silently change what
the gateway considers approved.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from evidence.schema import IdentitySource, ToolBinding

__all__ = ["GatewayConfig", "UpstreamAuth", "UpstreamHttp"]


class UpstreamAuth(BaseModel):
    """Authentication for a remote upstream MCP server.

    Only the *environment variable name* is stored here — the token itself is
    resolved at startup and never appears in config, evidence, or logs.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["bearer"] = "bearer"
    token_env: str = Field(min_length=1)


class UpstreamHttp(BaseModel):
    """Streamable-HTTP upstream: the gateway calls a remote MCP server."""

    model_config = ConfigDict(extra="forbid")

    transport: Literal["http"] = "http"
    url: str = Field(min_length=1)
    auth: UpstreamAuth | None = None
    #: Overrides ``upstream_timeout_s`` for HTTP requests when set.
    timeout_s: float | None = Field(default=None, gt=0)

    @field_validator("url")
    @classmethod
    def _http_scheme(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("upstream.url must start with http:// or https://")
        return value


class GatewayConfig(BaseModel):
    """Everything the gateway needs to run against one upstream server.

    ``principal`` is a *declared* identity (stdio transport, pilot
    scope): nothing authenticates it, which is why every decision event
    records ``identity_source`` alongside it.

    Exactly one upstream form is required:

    - ``upstream_command`` — stdio (the gateway spawns the MCP server);
    - ``upstream`` — streamable HTTP (remote MCP server).
    """

    model_config = ConfigDict(extra="forbid")

    gateway_id: str = Field(min_length=1)
    principal: str = Field(min_length=1)
    identity_source: IdentitySource = IdentitySource.DECLARED
    policy_version: str = Field(min_length=1)
    config_version: str = Field(min_length=1)
    #: Approved tool bindings — a call is allowed only when name AND
    #: schema hash match one of these.
    bindings: list[ToolBinding] = Field(default_factory=list)
    #: Argv used to spawn the real MCP server (stdio transport).
    upstream_command: list[str] | None = Field(default=None, min_length=1)
    #: Remote MCP server over streamable HTTP (mutually exclusive with
    #: ``upstream_command``).
    upstream: UpstreamHttp | None = None
    #: When set, injected into allowed tool calls as the idempotency key
    #: before forwarding (unless the client already supplied one).
    idempotency_argument_name: str | None = None
    upstream_timeout_s: float = Field(default=5.0, gt=0)

    @model_validator(mode="after")
    def _exactly_one_upstream(self) -> GatewayConfig:
        if self.upstream_command is None and self.upstream is None:
            raise ValueError("one of upstream_command (stdio) or upstream (http) is required")
        if self.upstream_command is not None and self.upstream is not None:
            raise ValueError("upstream_command and upstream are mutually exclusive")
        return self

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GatewayConfig:
        """Validate a plain config dict (unknown fields rejected)."""
        return cls.model_validate(data)

    @classmethod
    def from_json_file(cls, path: str | Path) -> GatewayConfig:
        """Load and validate the config from a UTF-8 JSON file."""
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
