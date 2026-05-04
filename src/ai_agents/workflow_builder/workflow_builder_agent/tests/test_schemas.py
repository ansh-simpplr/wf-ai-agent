"""Tests for workflow_builder_agent schemas."""

from ai_agents.workflow_builder.workflow_builder_agent.schemas import (
    WorkflowBuilderAgentRequest,
)


class TestRequest:
    def test_valid_request(self):
        req = WorkflowBuilderAgentRequest(input_data="test")
        assert req.input_data == "test"
