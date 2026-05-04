"""Shared test fixtures for infrastructure tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def mock_pipeline_context():
    """Mock the pipeline dependencies so agent routes can be tested without
    vault, Langfuse, or AI Config."""
    from api.observability.pipeline import PipelineContext

    ctx = PipelineContext(
        smtip_tid="test-tenant",
        smtip_feature="test-feature",
        user_id="test-user",
        session_id="test-session",
        trace_id="test-trace-id",
        trace_name="test-app",
        all_tags=["test-tenant", "test-feature"],
        metadata={},
    )
    return ctx


@pytest.fixture
def client():
    """TestClient with mocked pipeline dependencies."""
    with (
        patch(
            "api.observability.pipeline.get_agent_configs",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch("api.observability.pipeline.trace_llm") as mock_trace,
        patch("api.observability.pipeline.trace_external_call") as mock_external,
    ):
        mock_trace.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_trace.return_value.__exit__ = MagicMock(return_value=False)
        mock_external.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_external.return_value.__exit__ = MagicMock(return_value=False)

        from api import app

        yield TestClient(app)
