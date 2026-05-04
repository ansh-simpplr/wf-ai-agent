"""FastAPI pipeline dependency module.

Provides composable FastAPI dependencies that layer tracing, AI config
retrieval, and prompt synchronisation onto route handlers.  All three are
created via ``create_pipeline_dependencies()`` which returns dependency
callables wired to the correct config:

1. ``get_pipeline_context``  — async-generator dependency that opens the
   Langfuse root span and yields a ``PipelineContext``.  The context
   manager stays open for the lifetime of the request, recording success
   or failure after the handler returns.
2. ``require_ai_config``     — async dependency that fetches tenant AI
   configuration (traced child span).  Raises 403/503 on failure.
3. ``require_prompt_sync``   — async dependency that synchronises prompts
   from Langfuse or local files (traced child span).

Tracing container model
-----------------------
- High-cardinality structured per-trace data (tenant_id, feature_name,
  agent_id, deployment, etc.) lives in the Langfuse trace's metadata dict,
  built by ``simpplr_tracing.build_trace_metadata``. The SDK's ``trace_llm``
  extracts ``user_id`` and ``session_id`` from metadata and applies them as
  Langfuse first-class fields automatically.
- Tags are enumerable categorical classifiers only — trace_type, framework,
  environment. Written by ``_build_tags`` as a small literal list (3 entries),
  not built from request data. Structured key:value data does NOT go in tags.
- Outcome metadata (status, duration, error) is recorded via
  ``simpplr_tracing.build_outcome_metadata`` on success/failure.
"""

import functools
import json
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any, AsyncGenerator, Callable

from ai_infra_python_sdk_core.ai_infra.prompt.langfuse_prompt import (
    sync_prompts_to_files_in_crewai,
)
from fastapi import Depends, Header, Request
from fastapi.exceptions import RequestValidationError as _RequestValidationError
from fastapi.websockets import WebSocket
from pydantic import BaseModel
from simpplr_tracing import (
    build_outcome_metadata,
    build_trace_metadata,
    get_current_trace_id,
    set_business_context,
    trace_external_call,
    trace_llm,
)

from api.constants import ROUTER_PREFIX, ServiceConfig
from api.exceptions import (
    AppException,
    BadRequestError,
    ForbiddenError,
    ServiceUnavailableError,
)
from api.tenant import TenantConfigUnavailableError, _get_connection
from utils.logging_config import get_logger_without_crew_context

logger = get_logger_without_crew_context(__name__)

_ROOT_SPAN_NAME = "AgentRequest"
_CONFIG_FETCH_SPAN_NAME = "AgentConfigFetch"
_PROMPT_FETCH_SPAN_NAME = "PromptFetch"


# ═══════════════════════════════════════════════════════════════════════════
# Agent Config client — shared singleton from tenant.py
# ═══════════════════════════════════════════════════════════════════════════


async def get_agent_configs(smtip_tid: str, smtip_feature: str) -> Any:
    """Fetch agent config for the given tenant and feature."""
    smtip_tid = (smtip_tid or "").strip()
    smtip_feature = (smtip_feature or "").strip()
    conn = _get_connection()
    return await conn.client.get_config(smtip_tid, smtip_feature)


_get_agent_configs_impl = get_agent_configs


# ═══════════════════════════════════════════════════════════════════════════
# PipelineContext — shared state that flows through the dependency chain
# ═══════════════════════════════════════════════════════════════════════════


class PipelineContext(BaseModel):
    """Resolved context created by ``get_pipeline_context`` and consumed by
    route handlers and other pipeline dependencies.

    The handler should set ``handler_output`` before returning so the
    generator dependency can record it on the Langfuse span.
    """

    model_config = {"arbitrary_types_allowed": True}

    smtip_tid: str
    smtip_feature: str
    user_id: str
    session_id: str
    trace_id: str
    trace_name: str
    all_tags: list[str]
    metadata: dict[str, Any]
    correlation_id: str = ""
    user_input: str = ""
    root_obs: Any = None
    start_time: float = 0.0
    handler_output: str = ""
    resolved_model: str = ""


class RequestView(BaseModel):
    """Parsed request header/body fields for trace metadata construction."""

    model_config = {"frozen": True}

    smtip_tid: str
    smtip_feature: str
    user_id: str
    model: str = ""
    reasoning_effort: str | None
    correlation_id: str
    session_id: str
    conversation_id: str | None
    agent_name: str | None
    parent_trace_id: str | None = None


@dataclass(frozen=True)
class PreparedPipelineRequest:
    """Normalized request data used to build the pipeline context."""

    smtip_tid: str
    smtip_feature: str
    user_id: str
    session_id: str
    correlation_id: str
    trace_name: str
    all_tags: list[str]
    metadata: dict[str, Any]
    user_input: str
    body: dict[str, Any]


# ═══════════════════════════════════════════════════════════════════════════
# Internal helpers
# ═══════════════════════════════════════════════════════════════════════════


def _build_tags(*, svc: ServiceConfig, agent_framework: str | None) -> list[str]:
    """Build the Langfuse trace's tags — enumerable categorical only.

    Tags carry low-cardinality classification: trace_type (app/crew/chain),
    framework (crewai/openai-sdk/...), environment (dev/staging/prod). High-
    cardinality structured data (tenant, user, feature, agent_id, deployment, …)
    lives in the metadata dict and is applied to the trace by ``trace_llm``.

    Structured key:value data does NOT go here — that pattern was a
    pre-Langfuse-native workaround that pollutes the tag index.
    """
    framework = (agent_framework or svc.service_framework or "unknown").strip().lower()
    return [
        (svc.trace_type or "app").strip().lower() or "app",
        framework or "unknown",
        (svc.environment or "unknown").strip().lower() or "unknown",
    ]


def _build_metadata(
    request: RequestView,
    *,
    session_id: str,
    trace_id: str | None = None,
    correlation_id: str | None = None,
    trace_name: str,
    svc: ServiceConfig,
    agent_framework: str | None = None,
) -> dict[str, Any]:
    svc_dict = svc.model_dump(mode="json")
    if agent_framework is not None:
        svc_dict["service_framework"] = agent_framework

    meta = build_trace_metadata(
        tenant_id=request.smtip_tid,
        user_id=request.user_id or "system",
        session_id=session_id,
        feature_name=request.smtip_feature,
        model=request.model or "",
        trace_id=trace_id,
        correlation_id=correlation_id,
        reasoning_effort=request.reasoning_effort or None,
        conversation_id=request.conversation_id,
        agent_name=request.agent_name,
        **svc_dict,
    )
    meta["trace_name"] = trace_name
    meta["root_span_name"] = _ROOT_SPAN_NAME
    meta["all_tags"] = _build_tags(svc=svc, agent_framework=agent_framework)
    return meta  # type: ignore[no-any-return]


# ═══════════════════════════════════════════════════════════════════════════
# Extracted helpers — reduce cognitive complexity of the factory function
# ═══════════════════════════════════════════════════════════════════════════


def _validate_required_headers(smtip_tid: str, smtip_feature: str) -> None:
    """Raise ``BadRequestError`` if required SMTIP headers are blank."""
    if not smtip_tid:
        raise BadRequestError(
            "smtip_tid is required (x-smtip-tid header)",
            code="MISSING_HEADER",
        )
    if not smtip_feature:
        raise BadRequestError(
            "smtip_feature is required (x-smtip-feature header)",
            code="MISSING_HEADER",
        )


def _resolve_agent_framework(
    request_path: str,
    default_framework: str,
) -> str:
    """Return the agent-specific framework for *request_path*, or *default_framework*."""
    from ai_agents import AGENT_REGISTRY  # noqa: PLC0415

    normalized_request_path = request_path.rstrip("/")
    for agent in AGENT_REGISTRY.values():
        full_path = f"{ROUTER_PREFIX}{agent.meta.path}".rstrip("/")
        if normalized_request_path == full_path:
            return str(getattr(agent.agent_framework, "value", agent.agent_framework))
    return default_framework


async def _parse_request_body(raw_request: Request) -> dict[str, Any]:
    """Best-effort JSON body parse; returns empty dict on failure."""
    try:
        body = await raw_request.json()
        if isinstance(body, dict):
            return body
    except Exception:
        pass
    return {}


def _build_trace_name(
    smtip_feature: str, application_name: str, service_name: str
) -> str:
    """Return a low-cardinality request trace name."""
    if smtip_feature:
        return f"{service_name}/{smtip_feature}"
    return application_name


def _build_user_input(body: dict[str, Any]) -> str:
    """Serialize the request body while omitting internal pipeline state."""
    if not body:
        return ""
    return json.dumps({k: v for k, v in body.items() if k != "_pipeline_ctx"})


def _build_request_view(
    *,
    smtip_tid: str,
    smtip_feature: str,
    user_id: str,
    body: dict[str, Any],
    correlation_id: str,
    session_id: str,
    parent_trace_id: str | None,
) -> RequestView:
    """Create the immutable request view used for trace metadata."""
    body_parent = body.get("parent_trace_id")
    merged_parent = (parent_trace_id or "").strip() or (
        str(body_parent).strip() if body_parent not in (None, "") else ""
    )
    return RequestView(
        smtip_tid=smtip_tid,
        smtip_feature=smtip_feature,
        user_id=user_id,
        model=body.get("model") or "",
        reasoning_effort=body.get("reasoning_effort") or None,
        correlation_id=correlation_id,
        session_id=session_id,
        conversation_id=body.get("conversation_id") or None,
        agent_name=body.get("agent_name") or None,
        parent_trace_id=merged_parent or None,
    )


async def _prepare_pipeline_request(
    *,
    raw_request: Request,
    application_name: str,
    common_service_kwargs: ServiceConfig,
    x_smtip_tid: str,
    x_smtip_feature: str,
    x_smtip_uid: str | None,
    x_smtip_cid: str | None,
    x_smtip_sid: str | None,
    x_smtip_parent_trace_id: str | None,
) -> PreparedPipelineRequest:
    """Normalize headers/body and construct request trace metadata."""
    smtip_tid = x_smtip_tid.strip()
    smtip_feature = x_smtip_feature.strip()
    _validate_required_headers(smtip_tid, smtip_feature)

    agent_framework = _resolve_agent_framework(
        raw_request.url.path, common_service_kwargs.service_framework
    )
    body = await _parse_request_body(raw_request)
    session_id = (x_smtip_sid or "").strip() or str(uuid.uuid4())
    user_id = (x_smtip_uid or "").strip() or "system"
    correlation_id = (x_smtip_cid or "").strip()
    trace_name = _build_trace_name(
        smtip_feature, application_name, common_service_kwargs.service_name
    )

    request_view = _build_request_view(
        smtip_tid=smtip_tid,
        smtip_feature=smtip_feature,
        user_id=user_id,
        body=body,
        correlation_id=correlation_id,
        session_id=session_id,
        parent_trace_id=(str(x_smtip_parent_trace_id or "").strip() or None),
    )
    metadata = _build_metadata(
        request_view,
        session_id=session_id,
        correlation_id=correlation_id or None,
        trace_name=trace_name,
        svc=common_service_kwargs,
        agent_framework=agent_framework,
    )

    return PreparedPipelineRequest(
        smtip_tid=smtip_tid,
        smtip_feature=smtip_feature,
        user_id=user_id,
        session_id=session_id,
        correlation_id=correlation_id,
        trace_name=trace_name,
        all_tags=metadata["all_tags"],
        metadata=metadata,
        user_input=_build_user_input(body),
        body=body,
    )


def _ensure_trace_id(metadata: dict[str, Any]) -> str:
    """Return the current trace id, generating a fallback when OTEL is inactive."""
    trace_id = get_current_trace_id() or ""
    if not trace_id:
        trace_id = secrets.token_hex(16)
    metadata.setdefault("trace", {})["trace-id"] = trace_id
    return trace_id


def _set_request_business_context(
    prepared_request: PreparedPipelineRequest,
    *,
    common_service_kwargs: ServiceConfig,
) -> None:
    """Populate the tracing baggage for downstream spans."""
    set_business_context(
        tenant_id=prepared_request.smtip_tid,
        user_id=prepared_request.user_id,
        feature=prepared_request.smtip_feature,
        correlation_id=prepared_request.correlation_id or None,
        session_id=prepared_request.session_id,
        conversation_id=prepared_request.body.get("conversation_id"),
        application_name=common_service_kwargs.application_name,
        service=common_service_kwargs.service_name,
        source_name=common_service_kwargs.service_name,
        agent_name=prepared_request.body.get("agent_name"),
        trace_type=common_service_kwargs.trace_type or "app",
    )


def _build_pipeline_context(
    *,
    prepared_request: PreparedPipelineRequest,
    root_obs: Any,
    start_time: float,
    common_service_kwargs: ServiceConfig,
) -> PipelineContext:
    """Create the request pipeline context and initialize tracing baggage."""
    trace_id = _ensure_trace_id(prepared_request.metadata)
    _set_request_business_context(
        prepared_request, common_service_kwargs=common_service_kwargs
    )

    logger.info(
        "Request: trace_name=%s session=%s trace_id=%s",
        prepared_request.trace_name,
        prepared_request.session_id,
        trace_id,
    )

    return PipelineContext(
        smtip_tid=prepared_request.smtip_tid,
        smtip_feature=prepared_request.smtip_feature,
        user_id=prepared_request.user_id,
        session_id=prepared_request.session_id,
        trace_id=trace_id,
        correlation_id=prepared_request.correlation_id,
        trace_name=prepared_request.trace_name,
        all_tags=prepared_request.all_tags,
        metadata=prepared_request.metadata,
        user_input=prepared_request.user_input,
        root_obs=root_obs,
        start_time=start_time,
    )


def _record_success(
    root_obs: Any,
    user_input: str,
    handler_output: str,
    start: float,
    session_id: str,
) -> None:
    """Update the root span with success outcome."""
    latency = round(time.time() - start, 3)
    root_obs.update(
        input=user_input,
        output=handler_output or "",
        metadata=build_outcome_metadata("success", latency),
    )
    combined_log = f"user input - {user_input}\nagent output - {handler_output}"
    logger.info(
        "Success: session=%s latency=%.3fs combined_output=%s",
        session_id,
        latency,
        combined_log,
    )


def _record_failure(
    root_obs: Any,
    user_input: str,
    handler_output: str,
    start: float,
    error: Exception | None = None,
) -> None:
    """Update the root span with failure outcome."""
    latency = round(time.time() - start, 3)
    if error is not None:
        logger.exception("Failed: %s", error)
        root_obs.update(
            input=user_input,
            output=str(error),
            level="ERROR",
            metadata=build_outcome_metadata(
                "failure", latency, str(error), type(error).__name__
            ),
        )
    else:
        root_obs.update(
            input=user_input,
            output=handler_output or "",
            metadata=build_outcome_metadata("failure", latency),
        )


def _record_config_failure(ctx: PipelineContext, error: Exception) -> None:
    """Record an AI-config fetch failure on both the config span and root span."""
    elapsed = time.time() - ctx.start_time
    ctx.root_obs.update(
        input=ctx.user_input,
        output=None,
        level="ERROR",
        metadata=build_outcome_metadata(
            "failure", elapsed, str(error), type(error).__name__
        ),
    )


# ═══════════════════════════════════════════════════════════════════════════
# create_pipeline_dependencies — factory that wires config into DI functions
# ═══════════════════════════════════════════════════════════════════════════


def create_pipeline_dependencies(
    *,
    application_name: str,
    common_service_kwargs: ServiceConfig,
    agent_runtime_config: dict[str, Any],
    agent_prompt_config: dict[str, Any],
    agents_config_path: Any,
    tasks_config_path: Any,
    prompt_config_path: Any,
) -> tuple[Callable, Callable, Callable]:
    """Create the three FastAPI dependencies that form the request pipeline.

    Call this **once** at module level in ``routes.py`` to produce the
    dependency callables.  The returned functions close over the supplied
    configuration so that no global/mutable state is needed.

    Parameters
    ----------
    application_name : str
        Logical application name used as the default trace name.
    common_service_kwargs : ServiceConfig
        Service-level metadata forwarded to ``build_trace_metadata`` and
        ``_build_tags``.
    agent_runtime_config : dict
        Runtime configuration dict.
    agent_prompt_config : dict
        Prompt configuration dict.
    agents_config_path : Path
        Path to agents YAML config.
    tasks_config_path : Path
        Path to tasks YAML config.
    prompt_config_path : Path
        Path to prompt config file.

    Returns
    -------
    tuple of (get_pipeline_context, require_ai_config, require_prompt_sync)
    """

    from typing import Annotated

    # ── 1. get_pipeline_context ─────────────────────────────────────────
    async def get_pipeline_context(
        raw_request: Request,
        x_smtip_tid: str = Header(..., alias="x-smtip-tid"),
        x_smtip_feature: str = Header(..., alias="x-smtip-feature"),
        x_smtip_uid: str | None = Header(None, alias="x-smtip-uid"),
        x_smtip_cid: str | None = Header(None, alias="x-smtip-cid"),
        x_smtip_sid: str | None = Header(None, alias="x-smtip-sid"),
        x_smtip_parent_trace_id: str | None = Header(
            None, alias="x-smtip-parent-trace-id"
        ),
    ) -> AsyncGenerator[PipelineContext, None]:
        """Open a Langfuse root trace span and yield a ``PipelineContext``."""
        prepared_request = await _prepare_pipeline_request(
            raw_request=raw_request,
            application_name=application_name,
            common_service_kwargs=common_service_kwargs,
            x_smtip_tid=x_smtip_tid,
            x_smtip_feature=x_smtip_feature,
            x_smtip_uid=x_smtip_uid,
            x_smtip_cid=x_smtip_cid,
            x_smtip_sid=x_smtip_sid,
            x_smtip_parent_trace_id=x_smtip_parent_trace_id,
        )

        with trace_llm(metadata=prepared_request.metadata) as root_obs:
            root_obs.update(input=prepared_request.user_input)
            start_time = time.time()
            ctx = _build_pipeline_context(
                prepared_request=prepared_request,
                root_obs=root_obs,
                start_time=start_time,
                common_service_kwargs=common_service_kwargs,
            )

            try:
                yield ctx
                _record_success(
                    root_obs,
                    prepared_request.user_input,
                    ctx.handler_output,
                    start_time,
                    prepared_request.session_id,
                )
            except (AppException, _RequestValidationError):
                _record_failure(
                    root_obs,
                    prepared_request.user_input,
                    ctx.handler_output,
                    start_time,
                )
                raise
            except Exception as e:
                _record_failure(
                    root_obs,
                    prepared_request.user_input,
                    ctx.handler_output,
                    start_time,
                    error=e,
                )
                raise AppException(str(e)) from e

    # ── 2. require_ai_config ────────────────────────────────────────────
    async def require_ai_config(
        ctx: Annotated[PipelineContext, Depends(get_pipeline_context)],
    ) -> None:
        """Fetch agent config; raise 403/503 on failure.  Traced child span."""
        span_metadata: dict[str, Any] = {
            "correlation_id": ctx.correlation_id,
            "source": "api",
        }

        with trace_external_call(
            name=_CONFIG_FETCH_SPAN_NAME,
            call_type="api",
            trace_id=ctx.trace_id,
            metadata=span_metadata,
        ) as config_obs:
            try:
                configs = await get_agent_configs(ctx.smtip_tid, ctx.smtip_feature)
                config_obs.update(
                    output=str(configs),
                    metadata={"source": "api", "config_found": bool(configs)},
                )
                logger.info("Agent config verified (session=%s)", ctx.session_id)
            except (TenantConfigUnavailableError, Exception) as e:
                logger.warning("Agent config unavailable: %s", e)
                config_obs.update(level="ERROR", output=str(e))
                _record_config_failure(ctx, e)
                raise ServiceUnavailableError(
                    f"Agent config service unavailable: {e}",
                ) from e

        if not configs:
            elapsed = time.time() - ctx.start_time
            ctx.root_obs.update(
                input=ctx.user_input,
                output=None,
                level="ERROR",
                metadata=build_outcome_metadata(
                    "failure", elapsed, "No agent config found", "CONFIG_NOT_FOUND"
                ),
            )
            raise ForbiddenError(
                f"No agent config found for tenant={ctx.smtip_tid!r}",
            )

    # ── 3. require_prompt_sync ──────────────────────────────────────────
    async def require_prompt_sync(
        ctx: Annotated[PipelineContext, Depends(get_pipeline_context)],
    ) -> None:
        """Synchronise prompts from Langfuse or local files.  Traced child span."""
        agents_metadata = []
        for agent_dict in agent_prompt_config.get("Agents", []):
            if not isinstance(agent_dict, dict):
                continue
            for a_name, a_info in agent_dict.items():
                if not isinstance(a_info, dict):
                    continue
                agents_metadata.append(
                    {
                        "prompt_name": a_info.get("name", ""),
                        "prompt_type": "agent",
                        "agent_name": a_name,
                        "labels": a_info.get("Labels", []),
                        "version": a_info.get("Version", []),
                        "tags": a_info.get("Tags", []),
                    }
                )

        tasks_metadata = []
        for task_dict in agent_prompt_config.get("Tasks", []):
            if not isinstance(task_dict, dict):
                continue
            for t_name, t_info in task_dict.items():
                if not isinstance(t_info, dict):
                    continue
                tasks_metadata.append(
                    {
                        "prompt_name": t_info.get("name", ""),
                        "prompt_type": "task",
                        "task_name": t_name,
                        "labels": t_info.get("Labels", []),
                        "version": t_info.get("Version", []),
                        "tags": t_info.get("Tags", []),
                    }
                )

        prompt_metadata: dict[str, Any] = {
            "correlation_id": ctx.correlation_id,
            "source": "langfuse_or_local",
            "call_type": "api",
            "prompts": {
                "agents": agents_metadata,
                "tasks": tasks_metadata,
                "total_agents": len(agents_metadata),
                "total_tasks": len(tasks_metadata),
            },
        }

        with trace_external_call(
            name=_PROMPT_FETCH_SPAN_NAME,
            call_type="api",
            trace_id=ctx.trace_id,
            metadata=prompt_metadata,
        ) as prompt_obs:
            try:
                prompt_mgmt_enabled = agent_runtime_config.get(
                    "prompt_management", {}
                ).get("enabled", False)
                source = "langfuse" if prompt_mgmt_enabled else "local"

                if prompt_mgmt_enabled:
                    sync_prompts_to_files_in_crewai(
                        PROMPT_CONFIG_FILE=prompt_config_path,
                        AGENTS_FILE=agents_config_path,
                        TASKS_FILE=tasks_config_path,
                    )

                agents_content = (
                    agents_config_path.read_text()
                    if agents_config_path.exists() and agents_config_path.is_file()
                    else None
                )
                tasks_content = (
                    tasks_config_path.read_text()
                    if tasks_config_path.exists() and tasks_config_path.is_file()
                    else None
                )

                prompt_obs.update(
                    output=f"Prompts synced (from {source}).\nagents_config:\n{agents_content}\n\ntasks_config:\n{tasks_content}",
                    metadata={
                        "status": "success",
                        "source": source,
                        "prompt_management_enabled": prompt_mgmt_enabled,
                    },
                )
            except Exception as e:
                logger.warning("Prompt sync failed: %s", e)
                prompt_obs.update(
                    level="WARNING",
                    output=f"Failed: {e}",
                    metadata={"error": str(e)},
                )

    return get_pipeline_context, require_ai_config, require_prompt_sync


# ═══════════════════════════════════════════════════════════════════════════
# @ws_lifecycle  —  WebSocket accept / receive / validate / respond / close
# ═══════════════════════════════════════════════════════════════════════════


def trace_ws_lifecycle(**extra_metadata: Any) -> Callable:
    """WebSocket connection lifecycle decorator."""

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        async def wrapper(websocket: WebSocket) -> None:
            await websocket.accept()
            logger.info("WebSocket connected")

            try:
                await websocket.send_json({"type": "connected"})
                raw = await websocket.receive_text()
                request = json.loads(raw)
            except json.JSONDecodeError as e:
                logger.warning("WebSocket invalid JSON: %s", e)
                await websocket.send_json(
                    {"type": "error", "message": f"Invalid JSON: {e}"}
                )
                await websocket.close(code=1008)
                return
            except Exception as e:
                logger.warning("WebSocket request parse failed: %s", e)
                await websocket.send_json({"type": "error", "message": str(e)})
                await websocket.close(code=1008)
                return

            start = time.time()
            try:
                await websocket.send_json(
                    {"type": "progress", "message": "Running crew..."}
                )
                result = await fn(request)
                latency_seconds = round(time.time() - start, 3)

                data_payload = None
                if hasattr(result, "pydantic"):
                    if hasattr(result.pydantic, "model_dump"):
                        data_payload = result.pydantic.model_dump()
                    else:
                        data_payload = str(result.pydantic)
                elif hasattr(result, "model_dump"):
                    data_payload = result.model_dump()
                else:
                    data_payload = str(result)

                payload: dict[str, Any] = {
                    "success": True,
                    "data": data_payload,
                    "error": None,
                    "latency_seconds": latency_seconds,
                }
                if extra_metadata:
                    payload["metadata"] = extra_metadata
                await websocket.send_json({"type": "result", "payload": payload})

            except Exception as e:
                latency_seconds = round(time.time() - start, 3)
                logger.exception("WebSocket failed: %s", e)
                await websocket.send_json(
                    {
                        "type": "error",
                        "message": str(e),
                        "payload": {
                            "success": False,
                            "data": None,
                            "error": str(e),
                            "latency_seconds": latency_seconds,
                        },
                    }
                )
            finally:
                try:
                    await websocket.close()
                except Exception:
                    pass

        return wrapper

    return decorator
