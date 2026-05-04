"""Event payload unions, ErrorEvent, and end-payload builder for start events."""

from __future__ import annotations

from typing import Literal, Union

from pydantic import BaseModel, ConfigDict, Field

from .agent_run import (
    AgentRunEndEvent,
    AgentRunStartEvent,
)
from .base import LoggableModel
from .database import DatabaseEndEvent, DatabaseStartEvent
from .memory import (
    MemoryLoadEndEvent,
    MemoryLoadStartEvent,
    MemorySaveEndEvent,
    MemorySaveStartEvent,
    MemorySearchEndEvent,
    MemorySearchStartEvent,
)


class ErrorEvent(LoggableModel, BaseModel):
    """
    Error event for log_error().
    At DEBUG: message, error_type, and traceback are logged.
    At INFO: message and error_type only (no traceback).
    At WARNING/ERROR: only message (and optionally error_type) are logged.
    """

    model_config = ConfigDict(extra="forbid")

    event: str = Field(default="error", description="Event name")
    message: str = Field(description="Error message")
    error_type: str | None = Field(default=None, description="Exception type name")
    traceback: str | None = Field(
        default=None, description="Full traceback (logged only at DEBUG)"
    )


StartEventPayload = Union[
    AgentRunStartEvent,
    DatabaseStartEvent,
    MemoryLoadStartEvent,
    MemorySaveStartEvent,
    MemorySearchStartEvent,
]

EndEventPayload = Union[
    AgentRunEndEvent,
    DatabaseEndEvent,
    MemoryLoadEndEvent,
    MemorySaveEndEvent,
    MemorySearchEndEvent,
]


def _mandatory_from_start(start_payload: StartEventPayload) -> dict[str, str]:
    """Extract mandatory context (tenant_id, service_name, agent_id, session_id) from a start event."""
    return {
        "tenant_id": start_payload.tenant_id,
        "service_name": start_payload.service_name,
        "agent_id": start_payload.agent_id,
        "session_id": start_payload.session_id,
    }


def make_end_payload(
    start_payload: StartEventPayload,
    status: Literal["success", "failure"],
    duration_ms: int,
    error_type: str | None,
) -> EndEventPayload:
    """Build the matching end event from a start event payload."""
    tid = start_payload.tenant_id
    svc = start_payload.service_name
    aid = start_payload.agent_id
    sid = start_payload.session_id

    if isinstance(start_payload, AgentRunStartEvent):
        return AgentRunEndEvent(
            tenant_id=tid,
            service_name=svc,
            agent_id=aid,
            session_id=sid,
            status=status,
            duration_ms=duration_ms,
            error_type=error_type,
        )
    if isinstance(start_payload, DatabaseStartEvent):
        return DatabaseEndEvent(
            tenant_id=tid,
            service_name=svc,
            agent_id=aid,
            session_id=sid,
            status=status,
            duration_ms=duration_ms,
            error_type=error_type,
            event=start_payload.event,
            operation=start_payload.operation,
        )
    if isinstance(start_payload, MemoryLoadStartEvent):
        return MemoryLoadEndEvent(
            tenant_id=tid,
            service_name=svc,
            agent_id=aid,
            session_id=sid,
            status=status,
            duration_ms=duration_ms,
            error_type=error_type,
        )
    if isinstance(start_payload, MemorySaveStartEvent):
        return MemorySaveEndEvent(
            tenant_id=tid,
            service_name=svc,
            agent_id=aid,
            session_id=sid,
            status=status,
            duration_ms=duration_ms,
            error_type=error_type,
        )
    if isinstance(start_payload, MemorySearchStartEvent):
        return MemorySearchEndEvent(
            tenant_id=tid,
            service_name=svc,
            agent_id=aid,
            session_id=sid,
            status=status,
            duration_ms=duration_ms,
            error_type=error_type,
        )
    raise TypeError(f"Unknown start event type: {type(start_payload)}")
