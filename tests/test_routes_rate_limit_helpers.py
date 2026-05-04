"""Unit tests for the 429 detection helpers in api/routes.py."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
import requests

from api.routes import _extract_retry_after, _is_rate_limit_error


class TestIsRateLimitError:
    @pytest.mark.parametrize(
        "msg",
        [
            "Error code: 429",
            "429 Too Many Requests",
            "rate limit exceeded",
            "RateLimitError: too many requests",
        ],
    )
    def test_matches_429_messages(self, msg: str) -> None:
        assert _is_rate_limit_error(Exception(msg))

    @pytest.mark.parametrize(
        "msg",
        [
            "503 Service Unavailable",
            "Connection refused",
            "Timeout occurred",
            "401 Unauthorized",
        ],
    )
    def test_rejects_non_429(self, msg: str) -> None:
        assert not _is_rate_limit_error(Exception(msg))


class TestExtractRetryAfter:
    def test_from_direct_httperror(self) -> None:
        response = MagicMock(headers={"Retry-After": "30"})
        exc = requests.HTTPError("429 Too Many Requests", response=response)
        assert _extract_retry_after(exc) == "30"

    def test_walks_cause_chain(self) -> None:
        """If a deeper layer wraps the HTTPError, retry-after is still recoverable via __cause__."""
        response = MagicMock(headers={"Retry-After": "10"})
        inner = requests.HTTPError("429", response=response)
        outer = RuntimeError("crew failure")
        outer.__cause__ = inner
        assert _extract_retry_after(outer) == "10"

    def test_walks_context_chain(self) -> None:
        """Implicit chaining via __context__ is also followed."""
        response = MagicMock(headers={"Retry-After": "5"})
        inner = requests.HTTPError("429", response=response)
        outer = RuntimeError("wrapped")
        outer.__context__ = inner
        assert _extract_retry_after(outer) == "5"

    def test_returns_none_when_not_in_chain(self) -> None:
        """Plain Exception with no typed HTTPError in the chain → None (graceful degradation)."""
        assert _extract_retry_after(Exception("429 Too Many Requests")) is None

    def test_returns_none_when_header_absent(self) -> None:
        response = MagicMock(headers={})
        exc = requests.HTTPError("429", response=response)
        assert _extract_retry_after(exc) is None
