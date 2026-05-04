"""
Pydantic schemas for request/response validation and API contracts.

Agent-specific request/response schemas live in each agent's
``ai_agents/<team>/<agent>/schemas.py`` module. This file defines only
platform-level schemas: health, probe, error, and metrics responses.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

# ----- Health -----


class HealthResponse(BaseModel):
    """Health check response."""

    service: str = Field(..., description="Service name")
    status: Literal["healthy", "degraded", "unhealthy"] = Field(
        ..., description="Health status"
    )
    version: str = Field(..., description="API version")


class ProbeResponse(BaseModel):
    """Kubernetes probe response (startup, liveness, readiness)."""

    status: Literal["ok"] = Field(..., description="Probe status")


# ----- Error responses (RFC 7807-style) -----


class ErrorDetail(BaseModel):
    """Structured error payload for failed requests."""

    type: str = Field(
        default="about:blank",
        description="URI reference identifying the problem type",
    )
    title: str = Field(..., description="Short human-readable summary")
    status: int = Field(..., description="HTTP status code")
    detail: Optional[str] = Field(None, description="Human-readable explanation")
    code: Optional[str] = Field(None, description="Machine-readable error code")
    trace_id: Optional[str] = Field(None, description="Request/trace id for support")
    timestamp: Optional[str] = Field(None, description="ISO8601 timestamp")
    instance: Optional[str] = Field(None, description="Request path")


# ----- Metrics Response -----


class MetricsResponse(BaseModel):
    """Response model for service metrics."""

    concurrent_requests: int = Field(
        ..., description="Current number of concurrent requests being processed"
    )
    thread_pool_max_workers: int | None = Field(
        default=None,
        description="Maximum number of thread pool workers configured (CrewAI only)",
    )
    service: str = Field(..., description="Service name")
    timestamp: str = Field(..., description="ISO8601 timestamp")
