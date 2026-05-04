"""Tests for API health, probe, metrics endpoints, and route utilities."""

from unittest.mock import mock_open, patch

import pytest

from api.routes import require_rest_api_enabled, require_websocket_enabled


@pytest.mark.api
class TestHealthEndpoints:
    def test_root_health(self, client):
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"

    def test_startup_probe(self, client):
        response = client.get("/startUpProbe")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    def test_readiness_probe(self, client):
        response = client.get("/readinessProbe")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    def test_liveness_probe(self, client):
        response = client.get("/livenessProbe")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


class TestRequireRestApiEnabled:
    def test_enabled_passes(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    rest_api_enabled: true\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            require_rest_api_enabled()

    def test_disabled_raises_404(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    rest_api_enabled: false\n"
        )
        from api.exceptions import NotFoundError

        with patch("builtins.open", mock_open(read_data=yaml_content)):
            with pytest.raises(NotFoundError):
                require_rest_api_enabled()


class TestRequireWebsocketEnabled:
    def test_enabled_passes(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    websocket_enabled: true\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            require_websocket_enabled()

    def test_disabled_raises_404(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    websocket_enabled: false\n"
        )
        from api.exceptions import NotFoundError

        with patch("builtins.open", mock_open(read_data=yaml_content)):
            with pytest.raises(NotFoundError):
                require_websocket_enabled()


class TestMetricsEndpoint:
    def test_metrics(self, client):
        from api.constants import ROUTER_PREFIX

        response = client.get(f"{ROUTER_PREFIX}/metrics")
        assert response.status_code == 200
        data = response.json()
        assert "concurrent_requests" in data
        assert "thread_pool_max_workers" in data
        assert "service" in data
        assert "timestamp" in data


class TestRegisterAgentRoute:
    def test_registers_route(self):
        from unittest.mock import AsyncMock, MagicMock

        from fastapi import FastAPI
        from pydantic import BaseModel

        from api.routes import register_agent_route

        class FakeRequest(BaseModel):
            model: str = "gpt-4o"
            reasoning_effort: str | None = None

        class FakeResponse(BaseModel):
            result: str

        mock_agent = MagicMock()
        mock_agent.request_model = FakeRequest
        mock_agent.response_model = FakeResponse
        mock_agent.meta.agent_name = "test-agent"
        mock_agent.meta.path = "/test-agent"
        mock_agent.meta.description = "Test agent"
        mock_agent.meta.tags = ["test"]
        mock_agent.execute = AsyncMock(return_value=FakeResponse(result="ok"))

        app = FastAPI()
        target_router = __import__("fastapi", fromlist=["APIRouter"]).APIRouter()
        register_agent_route(target_router, mock_agent)
        app.include_router(target_router)

        assert any("/test-agent" in str(r.path) for r in app.routes)


class TestPrefixedHealthEndpoints:
    def test_prefixed_health(self, client):
        from api.constants import ROUTER_PREFIX

        response = client.get(f"{ROUTER_PREFIX}/health")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"

    def test_prefixed_startup(self, client):
        from api.constants import ROUTER_PREFIX

        response = client.get(f"{ROUTER_PREFIX}/startup")
        assert response.status_code == 200

    def test_prefixed_live(self, client):
        from api.constants import ROUTER_PREFIX

        response = client.get(f"{ROUTER_PREFIX}/live")
        assert response.status_code == 200

    def test_prefixed_ready(self, client):
        from api.constants import ROUTER_PREFIX

        response = client.get(f"{ROUTER_PREFIX}/ready")
        assert response.status_code == 200
