"""Central LLM Langfuse spans for OpenAI SDK traffic via the shared httpx pool.

Uses ``simpplr_tracing.langfuse_tracing.trace_external_call`` so ``execute()``
does not need manual wrappers: the API route sets a request-scoped ContextVar,
and ``GatewayHttpxClient`` wraps each gateway LLM ``send()`` with matching
metadata and truncated I/O.

CrewAI agents use ``GatewayLLM`` (``requests``), not this client; their tracing
stays on the existing ``run_with_tracing`` path.

If Langfuse span setup or teardown raises, the error is logged and the outbound
HTTP call still completes (best-effort observability).
"""

from __future__ import annotations

import contextvars
import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
from openai import DefaultAsyncHttpxClient
from simpplr_tracing.constants import LANGFUSE_LLM_PATH_PREFIXES

_logger = logging.getLogger(__name__)

_LLM_IO_MAX_CHARS = 500

_scope: contextvars.ContextVar[LLMRequestTraceScope | None] = contextvars.ContextVar(
    "simpplr_agents_llm_http_trace_scope",
    default=None,
)


@dataclass(frozen=True)
class LLMRequestTraceScope:
    """Immutable snapshot for Langfuse ``trace_external_call`` metadata."""

    agent_name: str
    trace_id: str | None
    model: str
    smtip_tid: str
    smtip_feature: str


def set_llm_request_trace_scope(
    *,
    agent_name: str,
    context: Any,
) -> contextvars.Token[LLMRequestTraceScope | None]:
    """Bind *agent_name* and *context* for the duration of ``execute()``."""
    scope = LLMRequestTraceScope(
        agent_name=agent_name,
        trace_id=getattr(context, "trace_id", None),
        model=getattr(context, "model", "") or "",
        smtip_tid=getattr(context, "smtip_tid", "") or "",
        smtip_feature=getattr(context, "smtip_feature", "") or "",
    )
    return _scope.set(scope)


def reset_llm_request_trace_scope(
    token: contextvars.Token[LLMRequestTraceScope | None],
) -> None:
    """Clear scope set by :func:`set_llm_request_trace_scope`."""
    _scope.reset(token)


def get_llm_request_trace_scope() -> LLMRequestTraceScope | None:
    """Return the current scope, or ``None`` when outside an agent request."""
    return _scope.get()


def _http_path(url: str) -> str:
    parsed = urlparse(str(url))
    return parsed.path or ""


def _path_targets_llm_gateway(path: str) -> bool:
    if not path:
        return False
    normalized = path if path.startswith("/") else f"/{path}"
    for prefix in LANGFUSE_LLM_PATH_PREFIXES:
        if normalized.startswith(prefix) or prefix in normalized:
            return True
    return False


def _infer_endpoint(path: str) -> str:
    if "/responses" in path:
        return "responses"
    if "completions" in path or "/chat/" in path:
        return "completions"
    if "embeddings" in path:
        return "embeddings"
    return "llm"


def _safe_snippet(data: bytes | None, max_chars: int = _LLM_IO_MAX_CHARS) -> str:
    if not data:
        return ""
    try:
        text = data.decode("utf-8", errors="replace")
    except Exception:
        return ""
    return text[:max_chars]


class GatewayHttpxClient(DefaultAsyncHttpxClient):
    """httpx client that emits one ``LLM:{agent}`` Langfuse span per gateway LLM call.

    Inherits from ``DefaultAsyncHttpxClient`` to preserve the OpenAI SDK's
    library defaults (10-min read timeout, 5s connect) instead of httpx's
    bare 5s default — see https://deepwiki.com/openai/openai-python/7.4.
    """

    async def send(
        self, request: httpx.Request, *args: Any, **kwargs: Any
    ) -> httpx.Response:
        path = _http_path(str(request.url))
        scope = get_llm_request_trace_scope()
        cm: Any = None
        obs: Any = None
        trace_entered = False
        if scope is not None and _path_targets_llm_gateway(path):
            try:
                from simpplr_tracing.langfuse_tracing import trace_external_call

                span_metadata: dict[str, Any] = {
                    "model": scope.model,
                    "endpoint": _infer_endpoint(path),
                    "smtip_tid": scope.smtip_tid,
                    "smtip_feature": scope.smtip_feature,
                }
                cm = trace_external_call(
                    name=f"LLM:{scope.agent_name}",
                    call_type="llm",
                    trace_id=scope.trace_id,
                    metadata=span_metadata,
                )
                obs = cm.__enter__()
                trace_entered = True
            except Exception:
                _logger.warning(
                    "llm gateway trace setup failed trace_id=%s agent_name=%s path=%s",
                    scope.trace_id,
                    scope.agent_name,
                    path,
                    exc_info=True,
                )
                cm = None
                obs = None

        response: httpx.Response | None = None
        exc_type: type[BaseException] | None = None
        exc_val: BaseException | None = None
        exc_tb: Any = None
        try:
            response = await super().send(request, *args, **kwargs)
            return response
        except BaseException as e:
            exc_type = type(e)
            exc_val = e
            exc_tb = e.__traceback__
            raise
        finally:
            if trace_entered and cm is not None:
                try:
                    if obs is not None:
                        req_bytes = request.content if request.content else b""
                        inp = _safe_snippet(req_bytes)
                        out = ""
                        if response is not None:
                            out = _safe_snippet(response.content)
                        if inp or out:
                            obs.update(
                                input=inp or None,
                                output=out or None,
                            )
                except Exception:
                    pass
                try:
                    cm.__exit__(exc_type, exc_val, exc_tb)
                except Exception:
                    tid = scope.trace_id if scope is not None else None
                    an = scope.agent_name if scope is not None else None
                    _logger.warning(
                        "llm gateway trace teardown failed trace_id=%s agent_name=%s",
                        tid,
                        an,
                        exc_info=True,
                    )
