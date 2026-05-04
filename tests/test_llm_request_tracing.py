"""Tests for api.llm_request_tracing — scope, gateway path matching, and GatewayHttpxClient."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import httpx
import pytest

from api.llm_request_tracing import (
    GatewayHttpxClient,
    _http_path,
    _infer_endpoint,
    _path_targets_llm_gateway,
    _safe_snippet,
    get_llm_request_trace_scope,
    reset_llm_request_trace_scope,
    set_llm_request_trace_scope,
)


def _make_context() -> SimpleNamespace:
    """Create a minimal context object for testing (duck-typed)."""
    return SimpleNamespace(
        smtip_tid="t1",
        smtip_feature="f1",
        model="auto-route",
        user_id="u1",
        session_id="s1",
        tags=[],
        trace_id="trace-1",
        correlation_id="cid-1",
        metadata={},
        reasoning_effort=None,
        server_request_id="req-1",
    )


# ---------------------------------------------------------------------------
# Path matching helpers
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_path_targets_llm_gateway() -> None:
    assert _path_targets_llm_gateway("/v1/responses") is True
    assert _path_targets_llm_gateway("/v1/chat/completions") is True
    assert _path_targets_llm_gateway("/health") is False


@pytest.mark.unit
def test_path_targets_llm_gateway_empty_and_prefix_match() -> None:
    assert _path_targets_llm_gateway("") is False
    assert _path_targets_llm_gateway("v1/responses") is True
    assert _path_targets_llm_gateway("proxy/v1/chat/foo") is True


@pytest.mark.unit
def test_http_path_from_url() -> None:
    assert _http_path("http://gateway.test/v1/responses?q=1") == "/v1/responses"
    assert _http_path("http://host") == ""


# ---------------------------------------------------------------------------
# Endpoint inference
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_infer_endpoint() -> None:
    assert _infer_endpoint("/v1/responses") == "responses"
    assert _infer_endpoint("/v1/chat/completions") == "completions"


@pytest.mark.unit
def test_infer_endpoint_embeddings_and_llm_fallback() -> None:
    assert _infer_endpoint("/v1/embeddings") == "embeddings"
    assert _infer_endpoint("/v1/management/models") == "llm"


@pytest.mark.unit
def test_infer_endpoint_chat_segment_without_completions_word() -> None:
    assert _infer_endpoint("/internal/v1/chat/custom") == "completions"


# ---------------------------------------------------------------------------
# Safe snippet truncation
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_safe_snippet_truncates_and_empty() -> None:
    assert _safe_snippet(None) == ""
    assert _safe_snippet(b"") == ""
    long_body = b"x" * 600
    assert len(_safe_snippet(long_body)) == 500
    assert _safe_snippet(b"hello", max_chars=3) == "hel"


@pytest.mark.unit
def test_safe_snippet_decode_error_returns_empty() -> None:
    class BadPayload:
        def __bool__(self) -> bool:
            return True

        def decode(self, encoding: str, errors: str = "replace") -> str:
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid")

    assert _safe_snippet(cast(Any, BadPayload())) == ""


# ---------------------------------------------------------------------------
# Scope management (ContextVar)
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_scope_set_reset() -> None:
    assert get_llm_request_trace_scope() is None
    ctx = _make_context()
    token = set_llm_request_trace_scope(agent_name="title_generator", context=ctx)
    scope = get_llm_request_trace_scope()
    assert scope is not None
    assert scope.agent_name == "title_generator"
    assert scope.trace_id == "trace-1"
    reset_llm_request_trace_scope(token)
    assert get_llm_request_trace_scope() is None


# ---------------------------------------------------------------------------
# GatewayHttpxClient integration
# ---------------------------------------------------------------------------


async def _echo(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": True})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_gateway_client_wraps_llm_send_with_trace_external_call() -> None:
    ctx = _make_context()
    token = set_llm_request_trace_scope(agent_name="title_generator", context=ctx)
    try:
        mock_cm = MagicMock()
        mock_obs = MagicMock()
        mock_cm.__enter__ = MagicMock(return_value=mock_obs)
        mock_cm.__exit__ = MagicMock(return_value=False)

        with patch(
            "simpplr_tracing.langfuse_tracing.trace_external_call",
            return_value=mock_cm,
        ) as mock_trace:
            mock_trace.return_value = mock_cm

            client = GatewayHttpxClient(transport=httpx.MockTransport(_echo))

            req = client.build_request(
                "POST",
                "http://gateway.test/v1/responses",
                json={"model": "gpt-4"},
            )
            resp = await client.send(req)

        assert resp.status_code == 200
        mock_cm.__enter__.assert_called_once()
        mock_cm.__exit__.assert_called_once()
        mock_obs.update.assert_called()
    finally:
        reset_llm_request_trace_scope(token)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_gateway_client_sends_when_trace_setup_raises() -> None:
    """Tracing must be best-effort: Langfuse init failures must not block the LLM HTTP call."""
    ctx = _make_context()
    token = set_llm_request_trace_scope(agent_name="title_generator", context=ctx)
    try:
        with (
            patch(
                "simpplr_tracing.langfuse_tracing.trace_external_call",
                side_effect=RuntimeError("trace boom"),
            ),
            patch("api.llm_request_tracing._logger.warning") as mock_warn,
        ):
            client = GatewayHttpxClient(transport=httpx.MockTransport(_echo))
            req = client.build_request(
                "POST",
                "http://gateway.test/v1/responses",
                json={"model": "gpt-4"},
            )
            resp = await client.send(req)
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}
        mock_warn.assert_called_once()
    finally:
        reset_llm_request_trace_scope(token)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_gateway_client_skips_when_no_scope() -> None:
    with patch("simpplr_tracing.langfuse_tracing.trace_external_call") as mock_trace:
        client = GatewayHttpxClient(transport=httpx.MockTransport(_echo))
        req = client.build_request("POST", "http://gateway.test/v1/responses", json={})
        await client.send(req)
        mock_trace.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_gateway_client_skips_trace_for_non_llm_path_even_with_scope() -> None:
    ctx = _make_context()
    token = set_llm_request_trace_scope(agent_name="title_generator", context=ctx)
    try:
        with patch(
            "simpplr_tracing.langfuse_tracing.trace_external_call",
        ) as mock_trace:
            client = GatewayHttpxClient(transport=httpx.MockTransport(_echo))
            req = client.build_request(
                "POST",
                "http://gateway.test/health",
                content=b"",
            )
            await client.send(req)
        mock_trace.assert_not_called()
    finally:
        reset_llm_request_trace_scope(token)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_gateway_send_transport_error_still_exits_trace_context() -> None:
    ctx = _make_context()
    token = set_llm_request_trace_scope(agent_name="title_generator", context=ctx)
    try:
        mock_cm = MagicMock()
        mock_obs = MagicMock()
        mock_cm.__enter__ = MagicMock(return_value=mock_obs)
        mock_cm.__exit__ = MagicMock(return_value=False)

        async def fail_transport(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down")

        with patch(
            "simpplr_tracing.langfuse_tracing.trace_external_call",
            return_value=mock_cm,
        ):
            client = GatewayHttpxClient(transport=httpx.MockTransport(fail_transport))
            req = client.build_request(
                "POST",
                "http://gateway.test/v1/responses",
                json={"x": 1},
            )
            with pytest.raises(httpx.ConnectError):
                await client.send(req)

        mock_cm.__exit__.assert_called_once()
        exc_type, _exc_val, _tb = mock_cm.__exit__.call_args[0]
        assert exc_type is httpx.ConnectError
    finally:
        reset_llm_request_trace_scope(token)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_gateway_obs_update_failure_does_not_block_exit() -> None:
    ctx = _make_context()
    token = set_llm_request_trace_scope(agent_name="title_generator", context=ctx)
    try:
        mock_cm = MagicMock()
        mock_obs = MagicMock()
        mock_obs.update.side_effect = RuntimeError("update boom")
        mock_cm.__enter__ = MagicMock(return_value=mock_obs)
        mock_cm.__exit__ = MagicMock(return_value=False)

        with patch(
            "simpplr_tracing.langfuse_tracing.trace_external_call",
            return_value=mock_cm,
        ):
            client = GatewayHttpxClient(transport=httpx.MockTransport(_echo))
            req = client.build_request(
                "POST",
                "http://gateway.test/v1/responses",
                json={"model": "gpt-4"},
            )
            resp = await client.send(req)

        assert resp.status_code == 200
        mock_cm.__exit__.assert_called_once()
    finally:
        reset_llm_request_trace_scope(token)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_gateway_cm_exit_failure_is_suppressed() -> None:
    ctx = _make_context()
    token = set_llm_request_trace_scope(agent_name="title_generator", context=ctx)
    try:
        mock_cm = MagicMock()
        mock_obs = MagicMock()
        mock_cm.__enter__ = MagicMock(return_value=mock_obs)
        mock_cm.__exit__ = MagicMock(side_effect=RuntimeError("exit boom"))

        with (
            patch(
                "simpplr_tracing.langfuse_tracing.trace_external_call",
                return_value=mock_cm,
            ),
            patch("api.llm_request_tracing._logger.warning") as mock_warn,
        ):
            client = GatewayHttpxClient(transport=httpx.MockTransport(_echo))
            req = client.build_request(
                "POST",
                "http://gateway.test/v1/responses",
                json={"model": "gpt-4"},
            )
            resp = await client.send(req)

        assert resp.status_code == 200
        mock_warn.assert_called()
    finally:
        reset_llm_request_trace_scope(token)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_gateway_skips_obs_update_when_bodies_empty() -> None:
    ctx = _make_context()
    token = set_llm_request_trace_scope(agent_name="title_generator", context=ctx)
    try:
        mock_cm = MagicMock()
        mock_obs = MagicMock()
        mock_cm.__enter__ = MagicMock(return_value=mock_obs)
        mock_cm.__exit__ = MagicMock(return_value=False)

        async def empty_ok(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=b"")

        with patch(
            "simpplr_tracing.langfuse_tracing.trace_external_call",
            return_value=mock_cm,
        ):
            client = GatewayHttpxClient(transport=httpx.MockTransport(empty_ok))
            req = client.build_request(
                "POST",
                "http://gateway.test/v1/responses",
                content=b"",
            )
            resp = await client.send(req)

        assert resp.status_code == 200
        mock_obs.update.assert_not_called()
    finally:
        reset_llm_request_trace_scope(token)
