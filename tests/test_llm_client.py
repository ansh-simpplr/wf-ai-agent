"""Tests for api.llm_client — URL normalization and header construction."""

from __future__ import annotations

from api.llm_client import (
    build_openai_sdk_headers,
    normalize_openai_base_url,
)


class TestNormalizeOpenaiBaseUrl:
    def test_strips_responses(self):
        result = normalize_openai_base_url("http://gw/v1/responses")
        assert result == "http://gw/v1"

    def test_strips_chat_completions(self):
        result = normalize_openai_base_url("http://gw/v1/chat/completions")
        assert result == "http://gw/v1"

    def test_strips_completions(self):
        result = normalize_openai_base_url("http://gw/v1/completions")
        assert result == "http://gw/v1"

    def test_no_suffix(self):
        result = normalize_openai_base_url("http://gw/v1")
        assert result == "http://gw/v1"

    def test_trailing_slash(self):
        result = normalize_openai_base_url("http://gw/v1/responses/")
        assert result == "http://gw/v1"

    def test_whitespace(self):
        result = normalize_openai_base_url("  http://gw/v1  ")
        assert result == "http://gw/v1"


class TestBuildOpenaiSdkHeaders:
    def test_basic_headers(self):
        from ai_agents.base import AgentExecutionContext

        ctx = AgentExecutionContext(
            smtip_tid="tenant-1",
            smtip_feature="feature-1",
            model="gpt-4o",
            user_id="user-1",
            session_id="session-1",
            tags=[],
            trace_id="trace-123",
            correlation_id="corr-456",
            metadata={},
            reasoning_effort=None,
            server_request_id="req-1",
        )
        headers = build_openai_sdk_headers(ctx)
        assert headers["x-smtip-tid"] == "tenant-1"
        assert headers["x-smtip-feature"] == "feature-1"
        assert headers["x-smtip-cid"] == "corr-456"
        assert headers["trace-id"] == "trace-123"

    def test_no_optional_headers(self):
        from ai_agents.base import AgentExecutionContext

        ctx = AgentExecutionContext(
            smtip_tid="tenant-1",
            smtip_feature="feature-1",
            model="gpt-4o",
            user_id=None,
            session_id="session-1",
            tags=[],
            trace_id=None,
            correlation_id=None,
            metadata={},
            reasoning_effort=None,
            server_request_id="req-1",
        )
        headers = build_openai_sdk_headers(ctx)
        assert "x-smtip-cid" not in headers
        assert "trace-id" not in headers


class TestGetOpenaiSdkBaseUrl:
    def test_from_responses_endpoint(self):
        from api.llm_client import get_openai_sdk_base_url

        result = get_openai_sdk_base_url()
        assert result.endswith("/v1") or "llm-orchestrator" in result

    def test_strips_suffix(self):
        from unittest.mock import patch

        from api.llm_client import get_openai_sdk_base_url

        with (
            patch("api.llm_client.LLM_RESPONSES_ENDPOINT", "http://gw/v1/responses"),
            patch(
                "api.llm_client.LLM_COMPLETIONS_ENDPOINT",
                "http://gw/v1/chat/completions",
            ),
        ):
            result = get_openai_sdk_base_url()
        assert result == "http://gw/v1"

    def test_fallback(self):
        from unittest.mock import patch

        from api.llm_client import get_openai_sdk_base_url

        with (
            patch("api.llm_client.LLM_RESPONSES_ENDPOINT", ""),
            patch("api.llm_client.LLM_COMPLETIONS_ENDPOINT", ""),
        ):
            result = get_openai_sdk_base_url()
        assert result == "https://llm-orchestrator-service/v1"
