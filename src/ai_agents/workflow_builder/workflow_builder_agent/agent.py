"""Workflow Builder Agent"""

from __future__ import annotations

from simpplr_agent_runtime import RegisteredAgent

from ai_agents.base import AgentExecutionContext

from .schemas import (
    WorkflowBuilderAgentPayload,
    WorkflowBuilderAgentRequest,
    WorkflowBuilderAgentResponse,
)


class WorkflowBuilderAgentAgent(
    RegisteredAgent[
        WorkflowBuilderAgentRequest,
        WorkflowBuilderAgentResponse,
    ]
):
    """Workflow Builder Agent"""

    async def execute(
        self,
        request: WorkflowBuilderAgentRequest,
        context: AgentExecutionContext,
    ) -> WorkflowBuilderAgentResponse:
        client = self.get_openai_client(context)
        response = await client.responses.parse(
            model=context.model or "auto-route",
            text_format=WorkflowBuilderAgentPayload,
            input=request.input_data,
        )
        parsed = getattr(response, "output_parsed", None)
        if parsed is None:
            raise ValueError("OpenAI SDK returned no parsed output")
        return WorkflowBuilderAgentResponse(
            id=context.server_request_id,
            data=parsed,
        )
