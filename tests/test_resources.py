"""Tests for api.resources — ResourceManager lifecycle and properties."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.resources import ResourceManager


class TestResourceManagerInit:
    def test_initial_state(self):
        rm = ResourceManager()
        assert rm._started is False
        assert rm._http_pool is None
        assert rm._redis_conn is None
        assert rm._postgres_conn is None
        assert rm.concurrent_requests == 0


class TestConcurrencyTracking:
    def test_track_request_start(self):
        rm = ResourceManager()
        rm.track_request_start()
        assert rm.concurrent_requests == 1
        rm.track_request_start()
        assert rm.concurrent_requests == 2

    def test_track_request_end(self):
        rm = ResourceManager()
        rm.track_request_start()
        rm.track_request_start()
        rm.track_request_end()
        assert rm.concurrent_requests == 1

    def test_track_request_end_floor_zero(self):
        rm = ResourceManager()
        rm.track_request_end()
        assert rm.concurrent_requests == 0


class TestHttpPool:
    def test_lazy_creates_http_pool(self):
        rm = ResourceManager()
        pool = rm.http_pool
        assert pool is not None
        assert rm._http_pool is pool
        pool2 = rm.http_pool
        assert pool2 is pool

    def test_http_pool_is_gateway_httpx_client(self):
        from api.llm_request_tracing import GatewayHttpxClient

        rm = ResourceManager()
        rm._start_http_pool()
        assert isinstance(rm._http_pool, GatewayHttpxClient)


class TestStartup:
    @pytest.mark.asyncio
    async def test_startup_idempotent(self):
        rm = ResourceManager()
        with (
            patch.object(rm, "_start_http_pool"),
            patch("api.resources._log"),
            patch("api.startup.bootstrap"),
        ):
            await rm.startup()
            assert rm._started is True
            await rm.startup()
            assert rm._started is True

    @pytest.mark.asyncio
    async def test_startup_failure_calls_shutdown(self):
        rm = ResourceManager()
        with (
            patch("api.startup.bootstrap", side_effect=RuntimeError("boom")),
            patch("api.resources._log"),
            patch.object(rm, "shutdown", new_callable=AsyncMock) as mock_shutdown,
        ):
            with pytest.raises(RuntimeError, match="boom"):
                await rm.startup()
            mock_shutdown.assert_awaited_once()
            assert rm._started is False


class TestShutdown:
    @pytest.mark.asyncio
    async def test_shutdown_cleans_resources(self):
        rm = ResourceManager()
        mock_pool = AsyncMock()
        rm._http_pool = mock_pool
        rm._started = True

        with (
            patch.object(rm, "_close_db_connections"),
            patch.object(rm, "_flush_tracing"),
        ):
            await rm.shutdown()

        mock_pool.aclose.assert_awaited_once()
        assert rm._http_pool is None
        assert rm._started is False


class TestFlushTracing:
    def test_flush_tracing_success(self):
        mock_provider = MagicMock()
        with patch(
            "opentelemetry.trace.get_tracer_provider", return_value=mock_provider
        ):
            ResourceManager._flush_tracing()
        mock_provider.force_flush.assert_called_once_with(timeout_millis=5000)

    def test_flush_tracing_no_force_flush(self):
        mock_provider = MagicMock(spec=[])
        with patch(
            "opentelemetry.trace.get_tracer_provider", return_value=mock_provider
        ):
            ResourceManager._flush_tracing()

    def test_flush_tracing_import_error(self):
        with patch(
            "opentelemetry.trace.get_tracer_provider",
            side_effect=ImportError("no otel"),
        ):
            ResourceManager._flush_tracing()


class TestCloseDbConnections:
    def test_close_redis_with_client(self):
        rm = ResourceManager()
        mock_client = MagicMock()
        mock_conn = MagicMock(client=mock_client)
        rm._redis_conn = mock_conn

        rm._close_db_connections()

        mock_client.close.assert_called_once()
        assert rm._redis_conn is None

    def test_close_handles_exception(self):
        rm = ResourceManager()
        mock_conn = MagicMock()
        mock_conn.client.close.side_effect = RuntimeError("close failed")
        rm._redis_conn = mock_conn

        rm._close_db_connections()
        assert rm._redis_conn is None

    def test_close_postgres_without_client(self):
        rm = ResourceManager()
        mock_conn = MagicMock(spec=["close"])
        rm._postgres_conn = mock_conn

        rm._close_db_connections()

        mock_conn.close.assert_called_once()
        assert rm._postgres_conn is None


class TestCreateOpenAIClient:
    @pytest.mark.asyncio
    async def test_creates_client_with_context(self):
        rm = ResourceManager()
        rm._start_http_pool()

        from ai_agents.base import AgentExecutionContext

        ctx = AgentExecutionContext(
            smtip_tid="t1",
            smtip_feature="f1",
            model="gpt-4o",
            user_id="u1",
            session_id="s1",
            tags=[],
            trace_id="tr1",
            correlation_id="c1",
            metadata={},
            reasoning_effort=None,
            server_request_id="r1",
        )
        with (
            patch("api.resources.os.getenv", return_value="test-key"),
            patch("api.constants.AI_CONFIG_API_BASE_URL", "http://gateway"),
        ):
            client = rm.create_openai_client(ctx)
            assert client is not None

        await rm._http_pool.aclose()

    @pytest.mark.asyncio
    async def test_creates_client_with_extra_headers(self):
        rm = ResourceManager()
        rm._start_http_pool()

        with (
            patch("api.resources.os.getenv", return_value="test-key"),
            patch("api.constants.AI_CONFIG_API_BASE_URL", "http://gateway"),
        ):
            client = rm.create_openai_client(extra_headers={"x-custom": "val"})
            assert client is not None

        await rm._http_pool.aclose()


class TestLazyProperties:
    def test_agent_config_connection(self):
        rm = ResourceManager()
        mock_conn = MagicMock()
        with patch("api.tenant._get_connection", return_value=mock_conn):
            result = rm.agent_config_connection
        assert result is mock_conn
