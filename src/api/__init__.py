"""Public API surface -- re-exports from ``api.app`` and ``api.resources``.

All application logic lives in dedicated modules:
- ``api.app``       -- FastAPI instance, lifespan, middleware, root routes
- ``api.resources`` -- ResourceManager (shared resource lifecycle)
- ``api.startup``   -- One-time bootstrap (env sync, vault loading)
- ``api.routes``    -- REST endpoints and agent auto-registration
"""

from api.app import app, run_api_server

__all__ = ["app", "run_api_server"]
