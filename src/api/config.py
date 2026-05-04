"""Runtime configuration loading and feature flags.

Sole responsibility: loading and querying runtime configuration.
Reason to change: configuration format or source changes.
"""

from __future__ import annotations

from typing import Any

import yaml
from pydantic import BaseModel

from api.constants import MASTER_CONFIG_PATH

_agent_runtime_config: dict[str, Any] | None = None


def get_agent_runtime_config(*, reload: bool = False) -> dict[str, Any]:
    """Return agent runtime config from ``master_config.yaml``.

    Use ``reload=True`` to re-read the file for dynamic endpoint toggles.
    """
    global _agent_runtime_config
    if reload or _agent_runtime_config is None:
        with open(MASTER_CONFIG_PATH, "r") as f:
            master = yaml.safe_load(f)
        if not isinstance(master, dict):
            master = {}
        runtime_config = master.get("agent_runtime_config", {})
        _agent_runtime_config = (
            runtime_config if isinstance(runtime_config, dict) else {}
        )
    return _agent_runtime_config


def is_rest_api_enabled(*, reload_config: bool = True) -> bool:
    """Return ``True`` if the REST API endpoint is enabled in runtime config."""
    config = get_agent_runtime_config(reload=reload_config)
    endpoints = config.get("endpoints")
    if not isinstance(endpoints, dict):
        endpoints = {}
    rest_api_enabled = endpoints.get("rest_api_enabled")
    if isinstance(rest_api_enabled, str):
        return rest_api_enabled.strip().lower() in {"1", "true", "yes", "on"}
    return rest_api_enabled is True


def is_websocket_enabled(*, reload_config: bool = True) -> bool:
    """Return ``True`` if the WebSocket endpoint is enabled in runtime config."""
    config = get_agent_runtime_config(reload=reload_config)
    endpoints = config.get("endpoints")
    if not isinstance(endpoints, dict):
        endpoints = {}
    ws_enabled = endpoints.get("websocket_enabled")
    if isinstance(ws_enabled, str):
        return ws_enabled.strip().lower() in {"1", "true", "yes", "on"}
    return ws_enabled is True


class AgentDefaults(BaseModel):
    """LLM defaults for a registered agent."""

    model_config = {"frozen": True}

    default_model: str = "auto-route"
    default_llm_api: str = "completions"
    default_max_output_tokens: int | None = None


_FALLBACK_DEFAULTS = AgentDefaults()


def get_agent_defaults(crew_type: str) -> AgentDefaults:
    """Return ``AgentDefaults`` for *crew_type* from the agent registry."""
    try:
        from ai_agents import AGENT_REGISTRY

        agent = AGENT_REGISTRY.get(crew_type)
        if agent is not None:
            return AgentDefaults(
                default_model=agent.default_model,
                default_llm_api=agent.default_llm_api,
                default_max_output_tokens=agent.default_max_output_tokens,
            )
    except ModuleNotFoundError as exc:
        if exc.name != "agents":
            raise
    return _FALLBACK_DEFAULTS
