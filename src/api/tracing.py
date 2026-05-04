"""OTEL, Langfuse, and CrewAI tracing initialization.

Sole responsibility: wire up all observability providers.
Reason to change: a tracing provider is added, removed, or reconfigured.

Extracted from ``api/__init__.py`` so the app module stays minimal.
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlparse

from utils.logging_config import get_infra_logger

_log = get_infra_logger("tracing")

_tracing_initialized = False


def _re_escape_host(url: str) -> str:
    """Extract the host(:port) from *url* and regex-escape it."""
    parsed = urlparse(url.strip().rstrip("/"))
    host = parsed.hostname or parsed.path
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return re.escape(host)


def _build_kafka_config() -> Any:
    """Build KafkaConfig from environment variables, or return None."""
    if os.getenv("KAFKA_ENABLED", "").lower() != "true":
        return None

    from simpplr_tracing import KafkaConfig

    brokers_raw = os.getenv("KAFKA_BOOTSTRAP_ADDRESS", "")
    brokers = [b.strip() for b in brokers_raw.split(",") if b.strip()]
    topic = os.getenv("KAFKA_TRACES_TOPIC")
    if brokers and topic:
        return KafkaConfig(brokers=brokers, topic=topic)
    if not brokers:
        _log.warning(
            "kafka_config_incomplete",
            message="KAFKA_ENABLED=true but KAFKA_BOOTSTRAP_ADDRESS not set",
        )
    else:
        _log.warning(
            "kafka_config_incomplete",
            message="KAFKA_ENABLED=true but KAFKA_TRACES_TOPIC not set",
        )
    return None


def setup_tracing(default_service_name: str) -> bool:
    """Initialize OTEL tracing with Coralogix + Kafka exporters (non-global),
    then Langfuse via ``init_langfuse_tracing()`` which owns the global
    TracerProvider and CrewAI instrumentation.

    ``SmtipHeaderMiddleware`` is registered at module level in ``api.app``
    because Starlette forbids adding middleware after the application starts.

    Returns ``True`` if tracing was initialized successfully,
    ``False`` otherwise.  Safe to call multiple times; only the
    first successful call takes effect.
    """
    global _tracing_initialized

    try:
        from simpplr_tracing import (
            CoralogixConfig,
            TracingConfig,
            init_langfuse_tracing,
            init_tracing,
        )
    except ModuleNotFoundError as e:
        if "simpplr_tracing" in str(e):
            _log.warning(
                "simpplr_tracing_not_installed",
                message="Install simpplr-python-tracing for OTEL tracing.",
            )
            return False
        raise

    try:
        env = os.getenv("ENVIRONMENT", "dev")
        svc = os.getenv("OTEL_SERVICE_NAME", default_service_name)
        svc_version = os.getenv("SERVICE_VERSION", "0.0.0")
        otel_url = os.getenv("OPENTELEMETRY_EXPORT_URL") or os.getenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT"
        )

        coralogix = CoralogixConfig(endpoint=otel_url) if otel_url else None

        if not _tracing_initialized:
            init_tracing(
                TracingConfig(
                    service_name=svc,
                    service_version=svc_version,
                    environment=env,
                    coralogix=coralogix,
                    kafka=_build_kafka_config(),
                    set_global_provider=False,
                    enable_fastapi=True,
                    enable_httpx=False,
                    enable_requests=False,
                )
            )
            gateway_url = os.getenv(
                "LLM_GATEWAY_URL", "https://llm-orchestrator-service"
            )
            excluded = "|".join(
                [
                    r".*vault\..*\.simpplr\.xyz.*",
                    r".*us\.cloud\.langfuse\.com.*",
                    r".*v3\..*\.simpplr\.xyz.*",
                    rf".*{_re_escape_host(gateway_url)}.*",
                ]
            )
            init_langfuse_tracing(excluded_urls=excluded)
            _tracing_initialized = True

        _log.info("tracing_initialized", service=svc, environment=env)
        return True
    except Exception:
        _log.warning("tracing_init_failed", exc_info=True)
        return False
