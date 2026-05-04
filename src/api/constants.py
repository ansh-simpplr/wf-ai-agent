"""
Constants and path definitions for the API layer.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel

from utils.paths import BASE_DIR

# ----- Config file paths -----

MASTER_CONFIG_PATH: Path = BASE_DIR / "master_config.yaml"
AGENTS_CONFIG_PATH: Path = BASE_DIR / "src" / "agents"  # base for agent discovery
PROMPT_CONFIG_PATH: Path = BASE_DIR / "master_config.yaml"

# ----- API / agent config defaults -----

AI_CONFIG_API_BASE_URL: str = os.getenv(
    "AI_CONFIG_API_BASE_URL", "https://llm-orchestrator-service"
)
ROUTER_PREFIX: str = "/v1/wf-ai-agent"
DOCS_PREFIX: str = "wf-ai-agent"
ENVIRONMENT: str = os.getenv("ENVIRONMENT", "dev")

# ----- Master config -----

with open(MASTER_CONFIG_PATH, "r") as file:
    master_config = yaml.safe_load(file)
    agent_runtime_config = master_config.get("agent_runtime_config", {})
    agent_prompt_config = master_config.get("agent_prompt_config", {})
    agent_registry_config = master_config["agent_registry_config"]

# ----- Environment -----

REGION = os.getenv("AWS_DEFAULT_REGION", "")
TRACE_TYPE = os.getenv("TRACE_TYPE", "app")
APPLICATION_NAME = "wf-ai-agent"

# ----- Service details from master config -----

SERVICE_ID = agent_registry_config["agent_id"]
SERVICE_NAME = agent_registry_config["name"]
SERVICE_DESCRIPTION = agent_registry_config["description"]
SERVICE_TEAM = agent_registry_config["owner"]["team"]
SERVICE_TOOLS = agent_registry_config.get("tools", [])
SERVICE_URL = agent_registry_config.get("endpoints", {}).get("dev", "")
SERVICE_FRAMEWORK = agent_registry_config.get("framework", "mixed")

try:
    USE_EXTERNAL_MEMORY = bool(agent_runtime_config["memory"]["short_term"])
except Exception:
    USE_EXTERNAL_MEMORY = False


class ServiceConfig(BaseModel):
    """Immutable service metadata used for tracing and observability."""

    model_config = {"frozen": True}

    application_name: str
    trace_type: str
    service_id: str
    service_name: str
    service_description: str
    service_framework: str
    service_tools: list[str]
    service_url: str
    service_team: str
    region: str
    environment: str


_COMMON_SERVICE_KWARGS = ServiceConfig(
    application_name=APPLICATION_NAME,
    trace_type=TRACE_TYPE,
    service_id=SERVICE_ID,
    service_name=SERVICE_NAME,
    service_description=SERVICE_DESCRIPTION,
    service_framework=SERVICE_FRAMEWORK,
    service_tools=SERVICE_TOOLS,
    service_url=SERVICE_URL,
    service_team=SERVICE_TEAM,
    region=REGION,
    environment=ENVIRONMENT,
)

# ----- LLM Endpoints -----

LLM_COMPLETIONS_ENDPOINT: str = f"{AI_CONFIG_API_BASE_URL}/v1/chat/completions"
LLM_RESPONSES_ENDPOINT: str = f"{AI_CONFIG_API_BASE_URL}/v1/responses"
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.1"))
LLM_MAX_OUTPUT_TOKENS: int | None = (
    int(val) if (val := os.getenv("LLM_MAX_OUTPUT_TOKENS")) else None
)
LLM_GATEWAY_TIMEOUT: int | None = (
    int(val) if (val := os.getenv("LLM_GATEWAY_TIMEOUT")) else None
)
LLM_CONTEXT_WINDOW_SIZE: int | None = (
    int(val) if (val := os.getenv("LLM_CONTEXT_WINDOW_SIZE")) else None
)

ENABLE_OBSERVABILITY: bool = os.getenv("ENABLE_OBSERVABILITY", "True").lower() == "true"

# ----- LLM Gateway error detection -----

LLM_GATEWAY_KEYWORDS: frozenset[str] = frozenset(
    [
        "connection",
        "timeout",
        "unreachable",
        "gateway",
        "503",
        "502",
        "504",
        "500",
        "timed out",
        "connect",
        "refused",
        "unavailable",
    ]
)
LLM_GATEWAY_ERROR_TYPES: frozenset[str] = frozenset(
    [
        "ConnectionError",
        "TimeoutError",
        "ConnectTimeout",
        "ReadTimeout",
    ]
)
