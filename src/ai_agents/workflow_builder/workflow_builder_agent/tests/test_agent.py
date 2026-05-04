"""Tests for workflow_builder_agent agent execute method."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from simpplr_agent_runtime import AgentMeta

from ai_agents.base import AgentExecutionContext
from ai_agents.workflow_builder.workflow_builder_agent.agent import WorkflowBuilderAgentAgent
from ai_agents.workflow_builder.workflow_builder_agent.schemas import (
    WorkflowBuilderAgentPayload,
    WorkflowBuilderAgentRequest,
)


def _make_context(**overrides: Any) -> AgentExecutionContext:
    kw: dict[str, Any] = {
        "smtip_tid": "t-123",
        "smtip_feature": "test-feature",
        "model": "gpt-4o",
        "user_id": "u-1",
        "session_id": "sess-1",
        "tags": ["t-123"],
        "trace_id": "tr-1",
        "correlation_id": "cor-1",
        "metadata": {},
        "reasoning_effort": None,
        "server_request_id": "req-1",
        "use_toon": False,
    }
    kw.update(overrides)
    return AgentExecutionContext(**kw)


def _make_agent() -> WorkflowBuilderAgentAgent:
    meta = AgentMeta(
        agent_name="workflow_builder_agent",
        path="/workflow-builder-agent",
        description="Workflow Builder Agent",
    )
    return WorkflowBuilderAgentAgent(meta=meta)


class TestExecuteSuccess:
    @pytest.mark.asyncio
    async def test_returns_response_with_parsed_data(self):
        from unittest.mock import MagicMock

        payload = WorkflowBuilderAgentPayload(result="summary text")
        mock_response = MagicMock(output_parsed=payload)

        mock_client = MagicMock()
        mock_client.responses.parse = AsyncMock(return_value=mock_response)

        agent = _make_agent()
        request = WorkflowBuilderAgentRequest(input_data="test input")
        context = _make_context()

        with patch.object(agent, "get_openai_client", return_value=mock_client):
            result = await agent.execute(request, context)

        assert result.data.result == "summary text"
        assert result.id == "req-1"
        assert result.error is None

    @pytest.mark.asyncio
    async def test_uses_auto_route_when_model_is_empty(self):
        from unittest.mock import MagicMock

        payload = WorkflowBuilderAgentPayload(result="ok")
        mock_response = MagicMock(output_parsed=payload)
        mock_client = MagicMock()
        mock_client.responses.parse = AsyncMock(return_value=mock_response)

        agent = _make_agent()
        request = WorkflowBuilderAgentRequest(input_data="test")
        context = _make_context(model="")

        with patch.object(agent, "get_openai_client", return_value=mock_client):
            await agent.execute(request, context)

        call_kwargs = mock_client.responses.parse.call_args.kwargs
        assert call_kwargs["model"] == "auto-route"


class TestExecuteNoParsedOutput:
    @pytest.mark.asyncio
    async def test_raises_value_error_when_output_parsed_is_none(self):
        from unittest.mock import MagicMock

        mock_response = MagicMock(spec=[])
        mock_client = MagicMock()
        mock_client.responses.parse = AsyncMock(return_value=mock_response)

        agent = _make_agent()
        request = WorkflowBuilderAgentRequest(input_data="bad input")
        context = _make_context()

        with (
            patch.object(agent, "get_openai_client", return_value=mock_client),
            pytest.raises(ValueError, match="no parsed output"),
        ):
            await agent.execute(request, context)
