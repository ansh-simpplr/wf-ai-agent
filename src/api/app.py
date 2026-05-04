"""FastAPI application factory and ASGI entry point.

Sole responsibility: create the FastAPI app, wire middleware, mount
routes, and delegate startup/shutdown to ``ResourceManager``.
Reason to change: a new middleware or root-level route is added.

External entry points::

    uvicorn api:app              # re-exported via api/__init__.py
    uvicorn api.app:app          # direct module path
"""

from __future__ import annotations

import os
import warnings
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import Request

from api.constants import (
    ROUTER_PREFIX,
    SERVICE_DESCRIPTION,
    SERVICE_NAME,
)
from api.resources import resources
from api.schemas import HealthResponse, ProbeResponse
from api.tracing import setup_tracing
from utils.logging_config import configure_logging, get_logger_without_crew_context

load_dotenv()
configure_logging()

warnings.filterwarnings("ignore", category=SyntaxWarning, module="pysbd")

_log = get_logger_without_crew_context("api.app")


# ── Kafka pipeline ────────────────────────────────────────────────────────


def _start_kafka_pipeline() -> None:
    """Start the Kafka pipeline thread if enabled (called during lifespan startup)."""
    if os.getenv("KAFKA_ENABLED", "false").lower() != "true":
        return
    try:
        from api.kafka_pipeline import start_kafka_pipeline_thread

        start_kafka_pipeline_thread()
    except ImportError:
        _log.warning(
            "kafka_pipeline_not_available",
            message="KAFKA_ENABLED=true but kafka_pipeline module not found",
        )


# ── Lifespan ──────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await resources.startup()
    setup_tracing(SERVICE_NAME)
    _start_kafka_pipeline()
    try:
        yield
    finally:
        await resources.shutdown()


# ── App creation ──────────────────────────────────────────────────────────

docs_url = f"{ROUTER_PREFIX}/docs"
openapi_url = f"{ROUTER_PREFIX}/openapi.json"
redoc_url = f"{ROUTER_PREFIX}/redoc"
root_path = os.getenv("ROOT_PATH", "")

app = FastAPI(
    title=SERVICE_NAME,
    description=SERVICE_DESCRIPTION,
    version="1.0.0",
    root_path=root_path,
    docs_url=docs_url,
    openapi_url=openapi_url,
    redoc_url=redoc_url,
    lifespan=lifespan,
)

_cors_origins_raw = os.getenv("CORS_ALLOWED_ORIGINS", "")
_cors_origins = [o.strip() for o in _cors_origins_raw.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins or ["http://localhost:3000"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

try:
    from simpplr_tracing import SmtipHeaderMiddleware

    app.add_middleware(SmtipHeaderMiddleware)
except ImportError:
    _log.warning(
        "smtip_header_middleware_unavailable",
        message="simpplr_tracing SmtipHeaderMiddleware not available — "
        "OTEL span attributes and X-Trace-Id response headers disabled",
    )


# ── Middleware ────────────────────────────────────────────────────────────


@app.middleware("http")
async def track_concurrent_requests(request: Request, call_next):  # type: ignore[no-untyped-def]
    resources.track_request_start()
    try:
        response = await call_next(request)
        return response
    finally:
        resources.track_request_end()


# ── Exception handlers + routes ───────────────────────────────────────────

from api.exceptions import register_exception_handlers  # noqa: E402
from api.routes import router as v1_router  # noqa: E402

register_exception_handlers(app)
app.include_router(v1_router)


# ── Root health + K8s probes ──────────────────────────────────────────────


@app.get("/", response_model=HealthResponse)
@app.get("/health", response_model=HealthResponse)
def root_health() -> HealthResponse:
    """Health at root for load balancers (same as {ROUTER_PREFIX}/health)."""
    return HealthResponse(
        service=SERVICE_NAME,
        status="healthy",
        version="1.0.0",
    )


@app.get("/startUpProbe", response_model=ProbeResponse)
@app.get("/readinessProbe", response_model=ProbeResponse)
@app.get("/livenessProbe", response_model=ProbeResponse)
def _probe() -> ProbeResponse:
    """Startup, readiness, and liveness probes: return success only."""
    return ProbeResponse(status="ok")


# ── CLI entry point ──────────────────────────────────────────────────────


def run_api_server(host: str = "0.0.0.0", port: int = 5000) -> None:
    """Run the API server with uvicorn."""
    import uvicorn

    uvicorn.run(app, host=host, port=port, reload=False)
