"""Tests for api.tracing — OTEL, Langfuse, and tracing setup."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

import api.tracing as tracing_module
from api.tracing import (
    _build_kafka_config,
    _re_escape_host,
    setup_tracing,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _reset_tracing() -> None:
    tracing_module._tracing_initialized = False


def _restore_tracing() -> None:
    tracing_module._tracing_initialized = True


# ---------------------------------------------------------------------------
# _re_escape_host
# ---------------------------------------------------------------------------


class TestReEscapeHost:
    def test_without_port(self):
        assert (
            _re_escape_host("https://vault.dev.simpplr.xyz/v1")
            == r"vault\.dev\.simpplr\.xyz"
        )

    def test_with_port(self):
        result = _re_escape_host("http://localhost:8080/api")
        assert "localhost" in result
        assert "8080" in result

    def test_plain_hostname(self):
        result = _re_escape_host("llm-orchestrator-service")
        assert result == r"llm\-orchestrator\-service"


# ---------------------------------------------------------------------------
# _build_kafka_config
# ---------------------------------------------------------------------------


class TestBuildKafkaConfig:
    def test_disabled_when_env_not_set(self):
        with patch.dict(os.environ, {}, clear=True):
            assert _build_kafka_config() is None

    def test_disabled_when_false(self):
        with patch.dict(os.environ, {"KAFKA_ENABLED": "false"}, clear=True):
            assert _build_kafka_config() is None

    def test_success(self):
        mock_kafka_config = MagicMock()
        mock_module = MagicMock(KafkaConfig=mock_kafka_config)

        with (
            patch.dict(
                os.environ,
                {
                    "KAFKA_ENABLED": "true",
                    "KAFKA_BOOTSTRAP_ADDRESS": "broker1:9092,broker2:9092",
                    "KAFKA_TRACES_TOPIC": "traces",
                },
                clear=True,
            ),
            patch.dict("sys.modules", {"simpplr_tracing": mock_module}),
        ):
            result = _build_kafka_config()
        assert result is not None

    def test_missing_brokers(self):
        with patch.dict(
            os.environ,
            {
                "KAFKA_ENABLED": "true",
                "KAFKA_BOOTSTRAP_ADDRESS": "",
                "KAFKA_TRACES_TOPIC": "traces",
            },
            clear=True,
        ):
            assert _build_kafka_config() is None

    def test_missing_topic(self):
        with patch.dict(
            os.environ,
            {
                "KAFKA_ENABLED": "true",
                "KAFKA_BOOTSTRAP_ADDRESS": "broker:9092",
            },
            clear=True,
        ):
            result = _build_kafka_config()
            assert result is None


# ---------------------------------------------------------------------------
# setup_tracing
# ---------------------------------------------------------------------------


class TestSetupTracing:
    def test_missing_simpplr_tracing(self):
        _reset_tracing()
        try:
            with patch.dict("sys.modules", {"simpplr_tracing": None}):
                result = setup_tracing("test-svc")
            assert result is False
        finally:
            _restore_tracing()

    def test_success_path(self):
        _reset_tracing()
        mock_module = MagicMock()
        try:
            with (
                patch.dict(
                    os.environ,
                    {"ENVIRONMENT": "test", "OTEL_SERVICE_NAME": "my-svc"},
                    clear=True,
                ),
                patch.dict("sys.modules", {"simpplr_tracing": mock_module}),
            ):
                result = setup_tracing("test-svc")
            assert result is True
            assert tracing_module._tracing_initialized is True
        finally:
            _restore_tracing()

    def test_idempotent(self):
        tracing_module._tracing_initialized = True
        mock_module = MagicMock()
        try:
            with (
                patch.dict("sys.modules", {"simpplr_tracing": mock_module}),
                patch.dict(os.environ, {"ENVIRONMENT": "test"}, clear=True),
            ):
                result = setup_tracing("test-svc")
            assert result is True
        finally:
            _restore_tracing()

    def test_set_global_provider_false(self):
        """TracingConfig must use set_global_provider=False."""
        mock_init = MagicMock()
        _reset_tracing()
        try:
            with (
                patch("simpplr_tracing.init_tracing", mock_init),
            ):
                setup_tracing("svc")
            config = mock_init.call_args[0][0]
            assert config.set_global_provider is False
        finally:
            _restore_tracing()

    def test_excluded_urls_passed_to_langfuse(self):
        """Verify excluded_urls is passed to init_langfuse_tracing."""
        mock_init = MagicMock()
        mock_langfuse = MagicMock()

        _reset_tracing()
        try:
            with (
                patch.dict(
                    "os.environ",
                    {"LLM_GATEWAY_URL": "https://my-gateway:9090/v1"},
                    clear=False,
                ),
                patch("simpplr_tracing.init_tracing", mock_init),
                patch("simpplr_tracing.init_langfuse_tracing", mock_langfuse),
            ):
                result = setup_tracing("svc")

            assert result is True
            mock_langfuse.assert_called_once()
            excluded = mock_langfuse.call_args[1]["excluded_urls"]
            assert "my\\-gateway" in excluded
            assert "9090" in excluded
        finally:
            _restore_tracing()

    def test_unrelated_import_error_reraises(self):
        """ModuleNotFoundError for unrelated packages is re-raised."""
        import builtins

        _real_import = builtins.__import__

        def _fake_import(name, *args, **kwargs):
            if name == "simpplr_tracing":
                raise ModuleNotFoundError("No module named 'some_other_dep'")
            return _real_import(name, *args, **kwargs)

        _reset_tracing()
        try:
            with patch("builtins.__import__", side_effect=_fake_import):
                with pytest.raises(ModuleNotFoundError, match="some_other_dep"):
                    setup_tracing("svc")
        finally:
            _restore_tracing()

    def test_init_failure_returns_false(self):
        """Returns False when init_tracing raises a runtime error."""
        _reset_tracing()
        try:
            with patch(
                "simpplr_tracing.init_tracing",
                side_effect=RuntimeError("tracing broke"),
            ):
                result = setup_tracing("svc")
            assert result is False
        finally:
            _restore_tracing()

    def test_default_service_name(self):
        """Uses default_service_name when OTEL_SERVICE_NAME not set."""
        mock_init = MagicMock()
        _reset_tracing()
        try:
            os.environ.pop("OTEL_SERVICE_NAME", None)
            with (
                patch("simpplr_tracing.init_tracing", mock_init),
            ):
                setup_tracing("my-default-agent")
            config = mock_init.call_args[0][0]
            assert config.service_name == "my-default-agent"
        finally:
            _restore_tracing()
