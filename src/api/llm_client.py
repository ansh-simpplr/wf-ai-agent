"""LLM gateway client helpers.

Sole responsibility: URL normalization and header construction for the
LLM gateway.  Client creation lives in ``api.resources.ResourceManager``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from api.constants import LLM_COMPLETIONS_ENDPOINT, LLM_RESPONSES_ENDPOINT

if TYPE_CHECKING:
    from ai_agents.base import AgentExecutionContext


def normalize_openai_base_url(url: str) -> str:
    """Convert endpoint-style URLs into an OpenAI SDK base URL."""
    normalized = url.strip().rstrip("/")
    for suffix in ("/responses", "/chat/completions", "/completions"):
        if normalized.endswith(suffix):
            return normalized[: -len(suffix)]
    return normalized


def get_openai_sdk_base_url() -> str:
    """Resolve the gateway base URL used by the OpenAI SDK client."""
    for candidate in (LLM_RESPONSES_ENDPOINT, LLM_COMPLETIONS_ENDPOINT):
        if candidate and str(candidate).strip():
            return normalize_openai_base_url(str(candidate))
    return "https://llm-orchestrator-service/v1"


def build_openai_sdk_headers(context: AgentExecutionContext) -> dict[str, str]:
    """Build gateway headers for OpenAI SDK-backed requests."""
    headers = {
        "x-smtip-tid": context.smtip_tid,
        "x-smtip-feature": context.smtip_feature,
    }
    if context.correlation_id:
        headers["x-smtip-cid"] = context.correlation_id
    if context.trace_id:
        headers["trace-id"] = context.trace_id
    return headers
