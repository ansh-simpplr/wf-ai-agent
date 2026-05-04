"""Centralized lifecycle for all shared application resources.

Sole responsibility: own, initialize, and shut down every shared resource
(thread pool, connection pools, singletons) in one place.
Reason to change: a new shared resource is added or its lifecycle changes.

Access the module-level ``resources`` singleton from anywhere::

    from api.resources import resources
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from openai import AsyncOpenAI

from api.llm_request_tracing import GatewayHttpxClient
from utils.logging_config import get_logger_without_crew_context

_log = get_logger_without_crew_context("resources")

__all__ = ["ResourceManager", "resources"]


class ResourceManager:
    """Owns every shared resource's full lifecycle (create -> use -> close).

    * ``startup()`` is called once from the FastAPI lifespan.
    * ``shutdown()`` tears down resources in reverse order.
    * Properties provide lazy access for resources needed after startup.
    """

    def __init__(self) -> None:
        self._http_pool: httpx.AsyncClient | None = None
        self._agent_config_conn: Any = None
        self._redis_conn: Any = None
        self._postgres_conn: Any = None
        self._concurrent_requests: int = 0
        self._started: bool = False

    # ── Lifecycle ─────────────────────────────────────────────────────────

    async def startup(self) -> None:
        """Initialize all resources.  Idempotent -- second call is a no-op.

        On partial failure any already-allocated resources are torn down
        so a subsequent ``startup()`` call starts clean.
        """
        if self._started:
            return

        from api.startup import bootstrap

        try:
            bootstrap()
            self._start_http_pool()
        except Exception:
            _log.error("startup_failed_cleaning_up", exc_info=True)
            await self.shutdown()
            raise
        self._started = True
        _log.info("resource_manager_started")

    async def shutdown(self) -> None:
        """Release all resources in reverse startup order."""
        self._close_db_connections()
        self._flush_tracing()
        if self._http_pool:
            await self._http_pool.aclose()
            self._http_pool = None
        self._agent_config_conn = None
        self._started = False
        _log.info("resource_manager_stopped")

    # ── Shared HTTP connection pool ───────────────────────────────────────

    def _start_http_pool(self) -> None:
        self._http_pool = GatewayHttpxClient(
            limits=httpx.Limits(
                max_connections=100,
                max_keepalive_connections=20,
            ),
            follow_redirects=True,
        )
        _log.info("http_pool_configured", max_connections=100)

    @property
    def http_pool(self) -> httpx.AsyncClient:
        """Shared ``httpx.AsyncClient`` for all outbound HTTP calls."""
        if self._http_pool is None:
            self._start_http_pool()
        if self._http_pool is None:
            raise RuntimeError("HTTP pool failed to initialize")
        return self._http_pool

    # ── OpenAI client factory ─────────────────────────────────────────────

    def create_openai_client(
        self,
        context: Any | None = None,
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> AsyncOpenAI:
        """Per-request ``AsyncOpenAI`` backed by the shared connection pool.

        Pass an ``AgentExecutionContext`` to auto-build gateway headers,
        or supply *extra_headers* directly.

        The OpenAI SDK will NOT close a user-provided ``http_client``,
        so per-request disposal of the ``AsyncOpenAI`` wrapper is safe --
        the underlying pool stays alive until ``shutdown()``.
        """
        from api.constants import AI_CONFIG_API_BASE_URL

        if context is not None and extra_headers is None:
            from api.llm_client import build_openai_sdk_headers

            extra_headers = build_openai_sdk_headers(context)

        base_url = f"{AI_CONFIG_API_BASE_URL.rstrip('/')}/v1"
        return AsyncOpenAI(
            base_url=base_url,
            api_key=os.getenv("OPENAI_API_KEY", ""),
            default_headers=extra_headers or {},
            http_client=self.http_pool,
            max_retries=0,
        )

    # ── AgentConfigConnection (lazy singleton) ────────────────────────────

    @property
    def agent_config_connection(self) -> Any:
        """Lazy-loaded ``AgentConfigConnection`` singleton."""
        if self._agent_config_conn is None:
            from api.tenant import _get_connection

            self._agent_config_conn = _get_connection()
        return self._agent_config_conn

    # ── Database connections (lazy, on-demand) ─────────────────────────────

    @property
    def redis_connection(self) -> Any:
        """Lazy-loaded Redis connection singleton."""
        if self._redis_conn is None:
            from db_connections.get_redis_connector import get_redis_connector

            self._redis_conn = get_redis_connector()
        return self._redis_conn

    @property
    def postgres_connection(self) -> Any:
        """Lazy-loaded PostgreSQL connection singleton."""
        if self._postgres_conn is None:
            from db_connections.get_sql_connector import get_sql_connector

            self._postgres_conn = get_sql_connector()
        return self._postgres_conn

    def _close_db_connections(self) -> None:
        """Best-effort shutdown for database connections."""
        for label, conn_ref in [
            ("redis", "_redis_conn"),
            ("postgres", "_postgres_conn"),
        ]:
            conn = getattr(self, conn_ref, None)
            if conn is None:
                continue
            try:
                client = getattr(conn, "client", None)
                if client is not None and hasattr(client, "close"):
                    client.close()
                elif hasattr(conn, "close"):
                    conn.close()
                _log.info("db_connection_closed", connection=label)
            except Exception:
                _log.warning(
                    "db_connection_close_failed", connection=label, exc_info=True
                )
            finally:
                setattr(self, conn_ref, None)

    # ── Tracing flush ─────────────────────────────────────────────────────

    @staticmethod
    def _flush_tracing() -> None:
        """Best-effort flush of tracing span exporters on shutdown."""
        try:
            from opentelemetry import trace

            provider = trace.get_tracer_provider()
            if hasattr(provider, "force_flush"):
                provider.force_flush(timeout_millis=5000)
                _log.info("tracing_flushed")
        except ImportError:
            pass
        except Exception:
            _log.warning("tracing_flush_failed", exc_info=True)

    # ── Concurrency tracking ─────────────────────────────────────────────

    @property
    def concurrent_requests(self) -> int:
        return self._concurrent_requests

    def track_request_start(self) -> None:
        self._concurrent_requests += 1

    def track_request_end(self) -> None:
        self._concurrent_requests = max(0, self._concurrent_requests - 1)


resources = ResourceManager()
