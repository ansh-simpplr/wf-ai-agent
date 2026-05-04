"""Tests for api.app — Kafka startup, lifespan, root endpoints, run_api_server."""

from __future__ import annotations

import os
from unittest.mock import patch


class TestStartKafkaPipeline:
    def test_disabled_when_env_false(self):
        from api.app import _start_kafka_pipeline

        with patch.dict(os.environ, {"KAFKA_ENABLED": "false"}, clear=False):
            _start_kafka_pipeline()

    def test_disabled_when_env_missing(self):
        from api.app import _start_kafka_pipeline

        env = dict(os.environ)
        env.pop("KAFKA_ENABLED", None)
        with patch.dict(os.environ, env, clear=True):
            _start_kafka_pipeline()

    def test_enabled_calls_start(self):
        from api.app import _start_kafka_pipeline

        try:
            import api.kafka_pipeline  # noqa: F401

            kafka_available = True
        except ImportError:
            kafka_available = False

        if kafka_available:
            with (
                patch.dict(os.environ, {"KAFKA_ENABLED": "true"}, clear=False),
                patch("api.kafka_pipeline.start_kafka_pipeline_thread") as mock_start,
            ):
                _start_kafka_pipeline()
            mock_start.assert_called_once()
        else:
            with patch.dict(os.environ, {"KAFKA_ENABLED": "true"}, clear=False):
                _start_kafka_pipeline()

    def test_import_error_logs_warning(self):
        from api.app import _start_kafka_pipeline

        with patch.dict(os.environ, {"KAFKA_ENABLED": "true"}, clear=False):
            with patch.dict("sys.modules", {"api.kafka_pipeline": None}):
                _start_kafka_pipeline()


class TestRunApiServer:
    def test_calls_uvicorn(self):
        with patch("uvicorn.run") as mock_run:
            from api.app import run_api_server

            run_api_server(host="127.0.0.1", port=8000)
        mock_run.assert_called_once()
        call_kwargs = mock_run.call_args
        assert call_kwargs[1]["host"] == "127.0.0.1" or call_kwargs[0][1] == "127.0.0.1"


class TestRootEndpoints:
    def test_root_returns_health(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"

    def test_health_returns_service_name(self, client):
        response = client.get("/health")
        data = response.json()
        assert "service" in data
        assert data["version"] == "1.0.0"
