"""
REST routes for registered agents.

Agent routes are auto-registered from ``ai_agents.AGENT_REGISTRY``
via the generic route factory at the bottom of this module.
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from fastapi import APIRouter, Depends
from openai import RateLimitError as OpenAIRateLimitError

from ai_agents.base import AgentExecutionContext
from api.config import is_rest_api_enabled
from api.config import is_websocket_enabled as is_websocket_enabled_runtime
from api.constants import (
    _COMMON_SERVICE_KWARGS,
    APPLICATION_NAME,
    MASTER_CONFIG_PATH,
    ROUTER_PREFIX,
    SERVICE_ID,
    SERVICE_NAME,
    agent_prompt_config,
    agent_runtime_config,
)
from api.constants import (
    AGENTS_CONFIG_PATH as _AGENTS_DIR,
)
from api.exceptions import (
    AgentBadRequestError,
    AppException,
    BadRequestError,
    LLMGatewayError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
)
from api.llm_request_tracing import (
    reset_llm_request_trace_scope,
    set_llm_request_trace_scope,
)
from api.observability.pipeline import PipelineContext, create_pipeline_dependencies
from api.resources import resources
from api.schemas import HealthResponse, MetricsResponse, ProbeResponse
from utils.logging_config import get_logger, get_logger_without_crew_context

load_dotenv()

logger = get_logger_without_crew_context("api")

router = APIRouter(prefix=ROUTER_PREFIX)


# ── Pipeline dependencies (DI) ──────────────────────────────────────────

# Prompt sync paths — these are used by the pipeline for CrewAI prompt management.
# In the registry architecture, each agent has its own config/ directory.
# The pipeline uses a "best-effort" approach: if the paths exist, sync them.
_agents_config_path = Path(_AGENTS_DIR) if isinstance(_AGENTS_DIR, str) else _AGENTS_DIR
_tasks_config_path = _agents_config_path  # placeholder — per-agent
_prompt_config_path = Path(MASTER_CONFIG_PATH)

(
    get_pipeline_context,
    require_ai_config,
    require_prompt_sync,
) = create_pipeline_dependencies(
    application_name=APPLICATION_NAME,
    common_service_kwargs=_COMMON_SERVICE_KWARGS,
    agent_runtime_config=agent_runtime_config,
    agent_prompt_config=agent_prompt_config,
    agents_config_path=_agents_config_path,
    tasks_config_path=_tasks_config_path,
    prompt_config_path=_prompt_config_path,
)


def require_rest_api_enabled() -> None:
    """Dependency: raise 404 if REST endpoint is disabled."""
    if not is_rest_api_enabled(reload_config=True):
        raise NotFoundError("This endpoint is currently disabled")


def require_websocket_enabled() -> None:
    """Dependency: raise 404 if WebSocket endpoint is disabled."""
    if not is_websocket_enabled_runtime(reload_config=True):
        raise NotFoundError("This endpoint is currently disabled")


# ----- Health -----


@router.get("/health", response_model=HealthResponse, tags=["Health & Monitoring"])
async def health() -> HealthResponse:
    """Health check for load balancers and readiness probes."""
    logger.debug("health_check_requested")
    return HealthResponse(
        service=SERVICE_NAME,
        status="healthy",
        version="1.0.0",
    )


@router.get("/startup", response_model=ProbeResponse, tags=["Health & Monitoring"])
async def startup_probe() -> ProbeResponse:
    """Startup probe: indicates the application has started."""
    return ProbeResponse(status="ok")


@router.get("/live", response_model=ProbeResponse, tags=["Health & Monitoring"])
async def liveness_probe() -> ProbeResponse:
    """Liveness probe: indicates the application is alive."""
    return ProbeResponse(status="ok")


@router.get("/ready", response_model=ProbeResponse, tags=["Health & Monitoring"])
async def readiness_probe() -> ProbeResponse:
    """Readiness probe: indicates the application is ready to receive traffic."""
    return ProbeResponse(status="ok")


@router.get("/metrics", response_model=MetricsResponse, tags=["Health & Monitoring"])
async def metrics() -> MetricsResponse:
    """Metrics endpoint for monitoring service performance and concurrency."""
    from datetime import datetime, timezone

    concurrent = resources.concurrent_requests

    return MetricsResponse(
        concurrent_requests=concurrent,
        service=SERVICE_NAME,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


# ---------------------------------------------------------------------------
# Generic route factory -- auto-registers agents from AGENT_REGISTRY
# ---------------------------------------------------------------------------

_STANDARD_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"description": "Success"},
    403: {"description": "Tenant not registered or agent not enabled"},
    404: {"description": "Endpoint disabled"},
    422: {"description": "Validation error"},
    429: {"description": "Rate limited by upstream LLM gateway"},
    500: {"description": "Internal server error"},
    503: {"description": "Service unavailable"},
}


def _is_rate_limit_error(error: BaseException) -> bool:
    """Detect a 429 from the upstream LLM gateway by message-sniff."""
    s = str(error).lower()
    return "429" in s or "too many requests" in s or "rate limit" in s


def _extract_retry_after(error: BaseException) -> str | None:
    """Walk the cause/context chain for a requests.HTTPError carrying Retry-After."""
    cur: BaseException | None = error
    while cur is not None:
        if isinstance(cur, requests.HTTPError) and cur.response is not None:
            return cur.response.headers.get("Retry-After")
        cur = cur.__cause__ or cur.__context__
    return None


def register_agent_route(
    target_router: APIRouter,
    registered_agent,
) -> None:
    """Create a POST route for a discovered agent and attach it to *target_router*."""

    RequestModel = registered_agent.request_model
    ResponseModel = registered_agent.response_model

    async def _handler(
        request: RequestModel,  # type: ignore[valid-type]
        ctx: PipelineContext = Depends(get_pipeline_context),
    ) -> ResponseModel:  # type: ignore[valid-type]
        import uuid as _uuid

        server_request_id = str(_uuid.uuid4())

        smtip_tid = ctx.smtip_tid or "-"
        smtip_feature = ctx.smtip_feature or "-"

        log = get_logger(
            "api",
            tenant_id=smtip_tid,
            service_name=smtip_feature,
            agent_id=SERVICE_ID,
            session_id=ctx.session_id or "-",
            component="api",
        )
        log.info(
            f"{SERVICE_NAME} {registered_agent.meta.agent_name} request",
            smtip_tid=smtip_tid,
            smtip_feature=smtip_feature,
            server_request_id=server_request_id,
        )

        try:
            ctx.resolved_model = registered_agent.default_model or ""
            context = AgentExecutionContext(
                smtip_tid=smtip_tid,
                smtip_feature=smtip_feature,
                model=registered_agent.default_model,
                user_id=ctx.user_id,
                session_id=ctx.session_id,
                tags=ctx.all_tags,
                trace_id=ctx.trace_id,
                correlation_id=ctx.correlation_id or None,
                metadata=ctx.metadata,
                reasoning_effort=None,
                server_request_id=server_request_id,
                use_toon=getattr(registered_agent, "use_toon", False),
            )
            trace_scope_token = set_llm_request_trace_scope(
                agent_name=registered_agent.meta.agent_name,
                context=context,
            )
            try:
                result = await registered_agent.execute(request, context)
            finally:
                reset_llm_request_trace_scope(trace_scope_token)
            ctx.handler_output = (
                result.model_dump_json()
                if hasattr(result, "model_dump_json")
                else str(result)
            )
            return result  # type: ignore[no-any-return]
        except AppException:
            raise
        except OpenAIRateLimitError as e:
            retry_after = (
                e.response.headers.get("retry-after")
                if getattr(e, "response", None) is not None
                else None
            )
            upstream_request_id = getattr(e, "request_id", None)
            log.warning(
                f"{SERVICE_NAME} {registered_agent.meta.agent_name} rate limited",
                retry_after=retry_after,
                upstream_request_id=upstream_request_id,
            )
            raise RateLimitError(
                str(e),
                retry_after=retry_after,
                upstream_request_id=upstream_request_id,
            ) from e
        except AgentBadRequestError as e:
            log.error(f"{SERVICE_NAME} bad request", error=str(e))
            raise BadRequestError(str(e)) from e
        except LLMGatewayError as e:
            log.error(
                f"{SERVICE_NAME} {registered_agent.meta.agent_name} gateway error",
                error=str(e),
            )
            raise ServiceUnavailableError(str(e)) from e
        except Exception as e:
            if _is_rate_limit_error(e):
                retry_after = _extract_retry_after(e)
                log.warning(
                    f"{SERVICE_NAME} {registered_agent.meta.agent_name} rate limited (crew)",
                    retry_after=retry_after,
                )
                raise RateLimitError(str(e), retry_after=retry_after) from e
            log.error(
                f"{SERVICE_NAME} {registered_agent.meta.agent_name} request failed",
                error=str(e),
                exc_info=True,
            )
            raise AppException("Internal processing error") from e

    handler_name = f"process_{registered_agent.meta.agent_name}_request"
    _handler.__name__ = handler_name
    _handler.__qualname__ = handler_name

    typed_signature = inspect.Signature(
        parameters=[
            inspect.Parameter(
                "request",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=RequestModel,
            ),
            inspect.Parameter(
                "ctx",
                inspect.Parameter.KEYWORD_ONLY,
                annotation=PipelineContext,
                default=Depends(get_pipeline_context),
            ),
        ],
        return_annotation=ResponseModel,
    )
    _handler.__signature__ = typed_signature  # type: ignore[attr-defined]

    target_router.add_api_route(
        registered_agent.meta.path,
        _handler,
        methods=["POST"],
        response_model=ResponseModel,
        status_code=200,
        summary=registered_agent.meta.description,
        tags=registered_agent.meta.tags,
        dependencies=[
            Depends(require_rest_api_enabled),
            Depends(require_ai_config),
            Depends(require_prompt_sync),
        ],
        responses=_STANDARD_RESPONSES,
    )


# Auto-register all discovered agents
from ai_agents import AGENT_REGISTRY  # noqa: E402

for _registered_agent in AGENT_REGISTRY.values():
    register_agent_route(router, _registered_agent)
