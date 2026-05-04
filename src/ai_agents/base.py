"""Local extensions to simpplr-agent-runtime base types.

Types that are identical to the runtime package should be imported
directly from ``simpplr_agent_runtime``. This module only defines
types that extend or depend on boilerplate-specific behavior.
"""

from __future__ import annotations

from typing import Any, Dict, List

from simpplr_agent_runtime.context import (
    AgentExecutionContext as _BaseExecutionContext,
)


class AgentExecutionContext(_BaseExecutionContext):
    """Extended execution context with boilerplate-specific fields."""

    use_toon: bool = False


# ---------------------------------------------------------------------------
# StandardCrewMixin – eliminates the identical __init__ boilerplate
# ---------------------------------------------------------------------------

try:
    from typing import TYPE_CHECKING

    from ai_infra_python_sdk_core.base_crew import (
        BaseAICrew,  # type: ignore[import-untyped]
    )

    if TYPE_CHECKING:
        from crewai import Task
        from crewai.agents.agent_builder.base_agent import BaseAgent

    class StandardCrewMixin(BaseAICrew):
        """Mixin providing the standard ``__init__`` that every CrewAI crew needs.

        Subclass this (together with ``@CrewBase``) in your agent's ``crew.py``.
        You only need to define the ``@agent``, ``@task``, and ``@crew`` methods
        -- the ``__init__`` is inherited.
        """

        agents: List[BaseAgent]
        tasks: List[Task]
        agents_config: Dict[str, Any]
        tasks_config: Dict[str, Any]

        def __init__(
            self,
            smtip_tid: str,
            smtip_feature: str,
            model: str,
            user_id: str,
            session_id: str,
            service_id: str,
            service_name: str,
            *,
            agent_id: str = "default",
            api: str = "completions",
            completions_endpoint: str | None = None,
            responses_endpoint: str | None = None,
            temperature: float | None = 0.7,
            max_output_tokens: int | None = None,
            reasoning_effort: str | None = None,
            instructions: str | None = None,
            trace_name: str = "crew-run",
            enable_observability: bool = True,
            use_crewai_external_memory: bool = False,
            storage_factory: Any = None,
            llm_gateway_timeout: int | None = None,
            retries: int | None = None,
        ):
            BaseAICrew.__init__(
                self,
                smtip_tid=smtip_tid,
                smtip_feature=smtip_feature,
                model=model,
                user_id=user_id,
                session_id=session_id,
                service_id=service_id,
                service_name=service_name,
                agent_id=agent_id,
                api=api,
                completions_endpoint=completions_endpoint,
                responses_endpoint=responses_endpoint,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                reasoning_effort=reasoning_effort,
                instructions=instructions,
                trace_name=trace_name,
                enable_observability=enable_observability,
                use_crewai_external_memory=use_crewai_external_memory,
                storage_factory=storage_factory,
                llm_gateway_timeout=llm_gateway_timeout,
                retries=retries,
            )

except ImportError:

    class StandardCrewMixin:  # type: ignore[no-redef]
        """Placeholder when ai-infra-python-sdk-core is not installed."""

        pass
