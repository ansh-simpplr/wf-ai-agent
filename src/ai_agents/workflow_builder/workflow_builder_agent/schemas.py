"""Request and response schemas for workflow_builder_agent."""

from __future__ import annotations

from pydantic import BaseModel, Field
from simpplr_agent_runtime import AgentResponse


class WorkflowBuilderAgentRequest(BaseModel):
    """Request model for workflow_builder_agent."""

    input_data: str = Field(..., description="Input data for the agent")


class WorkflowBuilderAgentPayload(BaseModel):
    """Structured output from the agent."""

    result: str = Field(..., description="Agent result")


WorkflowBuilderAgentResponse = AgentResponse[WorkflowBuilderAgentPayload]
