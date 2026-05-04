"""Tests for api.exceptions — custom exceptions and global exception handlers."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.exceptions import (
    AppException,
    BadRequestError,
    ForbiddenError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
    UnprocessableEntityError,
    _error_response,
    register_exception_handlers,
)

# ---------------------------------------------------------------------------
# AppException base
# ---------------------------------------------------------------------------


class TestAppException:
    def test_defaults(self):
        exc = AppException("something went wrong")
        assert exc.message == "something went wrong"
        assert exc.status_code == 500
        assert exc.code == "HTTP_500"
        assert exc.title == "Error 500"

    def test_custom_fields(self):
        exc = AppException("nope", status_code=418, code="TEAPOT", title="I'm a teapot")
        assert exc.status_code == 418
        assert exc.code == "TEAPOT"
        assert exc.title == "I'm a teapot"

    def test_str(self):
        assert str(AppException("boom")) == "boom"


# ---------------------------------------------------------------------------
# Subclasses
# ---------------------------------------------------------------------------


class TestBadRequestError:
    def test_defaults(self):
        exc = BadRequestError("invalid input")
        assert exc.status_code == 400
        assert exc.code == "BAD_REQUEST"
        assert exc.title == "Bad Request"
        assert exc.message == "invalid input"

    def test_custom_code(self):
        exc = BadRequestError("bad", code="MISSING_FIELD")
        assert exc.code == "MISSING_FIELD"


class TestForbiddenError:
    def test_defaults(self):
        exc = ForbiddenError()
        assert exc.status_code == 403
        assert exc.code == "FORBIDDEN"
        assert exc.message == "Forbidden"

    def test_custom_message(self):
        exc = ForbiddenError("no access")
        assert exc.message == "no access"


class TestNotFoundError:
    def test_defaults(self):
        exc = NotFoundError()
        assert exc.status_code == 404
        assert exc.code == "NOT_FOUND"

    def test_custom_message(self):
        exc = NotFoundError("Agent not found")
        assert exc.message == "Agent not found"


class TestUnprocessableEntityError:
    def test_defaults(self):
        exc = UnprocessableEntityError("bad payload")
        assert exc.status_code == 422
        assert exc.code == "UNPROCESSABLE"
        assert exc.title == "Unprocessable Entity"


class TestServiceUnavailableError:
    def test_defaults(self):
        exc = ServiceUnavailableError()
        assert exc.status_code == 503
        assert exc.code == "SERVICE_UNAVAILABLE"


class TestRateLimitError:
    def test_defaults(self):
        exc = RateLimitError()
        assert exc.status_code == 429
        assert exc.code == "RATE_LIMITED"
        assert exc.title == "Too Many Requests"
        assert exc.retry_after is None
        assert exc.upstream_request_id is None

    def test_carries_retry_after_and_request_id(self):
        exc = RateLimitError(
            "throttled", retry_after="30", upstream_request_id="req_abc123"
        )
        assert exc.retry_after == "30"
        assert exc.upstream_request_id == "req_abc123"


# ---------------------------------------------------------------------------
# _error_response helper
# ---------------------------------------------------------------------------


class TestErrorResponse:
    def _make_request(self, path: str = "/test") -> MagicMock:
        req = MagicMock()
        req.url.path = path
        req.state.trace_id = "tr-123"
        return req

    def test_basic_response(self):
        resp = _error_response(
            self._make_request(), 500, "Internal Server Error", detail="oops"
        )
        assert resp.status_code == 500
        import json

        body = json.loads(resp.body)
        assert body["title"] == "Internal Server Error"
        assert body["detail"] == "oops"
        assert body["status"] == 500
        assert body["trace_id"] == "tr-123"

    def test_custom_code_and_trace(self):
        resp = _error_response(
            self._make_request(),
            400,
            "Bad Request",
            code="CUSTOM",
            trace_id="override",
        )
        import json

        body = json.loads(resp.body)
        assert body["code"] == "CUSTOM"
        assert body["trace_id"] == "override"


# ---------------------------------------------------------------------------
# register_exception_handlers via TestClient
# ---------------------------------------------------------------------------


class TestRegisterExceptionHandlers:
    @pytest.fixture
    def app_with_handlers(self):
        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/raise-app")
        async def raise_app():
            raise AppException("app error", status_code=500)

        @app.get("/raise-not-found")
        async def raise_not_found():
            raise NotFoundError("missing thing")

        @app.get("/raise-generic")
        async def raise_generic():
            raise RuntimeError("unexpected")

        return app

    def test_app_exception_handler(self, app_with_handlers):
        client = TestClient(app_with_handlers, raise_server_exceptions=False)
        resp = client.get("/raise-app")
        assert resp.status_code == 500
        body = resp.json()
        assert body["detail"] == "app error"
        assert body["code"] == "HTTP_500"

    def test_not_found_handler(self, app_with_handlers):
        client = TestClient(app_with_handlers, raise_server_exceptions=False)
        resp = client.get("/raise-not-found")
        assert resp.status_code == 404
        body = resp.json()
        assert body["detail"] == "missing thing"

    def test_generic_exception_handler(self, app_with_handlers):
        client = TestClient(app_with_handlers, raise_server_exceptions=False)
        resp = client.get("/raise-generic")
        assert resp.status_code == 500
        body = resp.json()
        assert body["code"] == "INTERNAL_ERROR"

    def test_validation_error_handler(self, app_with_handlers):
        from pydantic import BaseModel

        @app_with_handlers.post("/validate")
        async def validate(item: BaseModel):
            return {}

        client = TestClient(app_with_handlers, raise_server_exceptions=False)
        resp = client.post("/validate", json="not-valid")
        assert resp.status_code == 422


class TestRateLimitHandler:
    @pytest.fixture
    def app_with_rate_limit(self):
        app = FastAPI()
        register_exception_handlers(app)

        @app.get("/throttled-with-header")
        async def throttled_with_header():
            raise RateLimitError("upstream throttled", retry_after="42")

        @app.get("/throttled-no-header")
        async def throttled_no_header():
            raise RateLimitError("upstream throttled")

        return app

    def test_emits_429_with_retry_after_header(self, app_with_rate_limit):
        client = TestClient(app_with_rate_limit, raise_server_exceptions=False)
        resp = client.get("/throttled-with-header")
        assert resp.status_code == 429
        assert resp.headers.get("retry-after") == "42"
        body = resp.json()
        assert body["code"] == "RATE_LIMITED"
        assert body["title"] == "Too Many Requests"

    def test_omits_retry_after_when_absent(self, app_with_rate_limit):
        client = TestClient(app_with_rate_limit, raise_server_exceptions=False)
        resp = client.get("/throttled-no-header")
        assert resp.status_code == 429
        assert "retry-after" not in {k.lower() for k in resp.headers.keys()}
