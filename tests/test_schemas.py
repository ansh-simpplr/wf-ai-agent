"""Tests for platform-level schemas in api.schemas."""

import pytest

from api.schemas import (
    ErrorDetail,
    HealthResponse,
    MetricsResponse,
    ProbeResponse,
)


class TestHealthResponse:
    def test_creation(self):
        resp = HealthResponse(service="my-svc", status="healthy", version="1.0.0")
        assert resp.service == "my-svc"
        assert resp.status == "healthy"
        assert resp.version == "1.0.0"

    def test_rejects_invalid_status(self):
        with pytest.raises(ValueError):
            HealthResponse(service="svc", status="unknown", version="1.0")

    def test_all_valid_statuses(self):
        for s in ("healthy", "degraded", "unhealthy"):
            resp = HealthResponse(service="svc", status=s, version="1.0")
            assert resp.status == s


class TestProbeResponse:
    def test_creation(self):
        resp = ProbeResponse(status="ok")
        assert resp.status == "ok"

    def test_rejects_invalid(self):
        with pytest.raises(ValueError):
            ProbeResponse(status="fail")


class TestErrorDetail:
    def test_minimal(self):
        err = ErrorDetail(title="Bad Request", status=400)
        assert err.type == "about:blank"
        assert err.title == "Bad Request"
        assert err.status == 400
        assert err.detail is None

    def test_full(self):
        err = ErrorDetail(
            type="urn:error:bad-input",
            title="Bad Request",
            status=400,
            detail="Missing field 'name'",
            code="MISSING_FIELD",
            trace_id="tr-1",
            timestamp="2025-01-01T00:00:00Z",
            instance="/api/v1/agent",
        )
        assert err.code == "MISSING_FIELD"
        assert err.trace_id == "tr-1"
        assert err.instance == "/api/v1/agent"


class TestMetricsResponse:
    def test_creation(self):
        resp = MetricsResponse(
            concurrent_requests=5,
            thread_pool_max_workers=50,
            service="my-svc",
            timestamp="2025-01-01T00:00:00Z",
        )
        assert resp.concurrent_requests == 5
        assert resp.thread_pool_max_workers == 50
