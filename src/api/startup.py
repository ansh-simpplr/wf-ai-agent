"""Application bootstrap and infrastructure wiring.

Sole responsibility: one-time startup side effects (env sync, vault loading).
Reason to change: infrastructure wiring requirements change.

Called once from ``ResourceManager.startup()`` during the FastAPI lifespan.
"""

from __future__ import annotations

import os

from api.constants import AI_CONFIG_API_BASE_URL
from utils.logging_config import get_logger_without_crew_context

_logger = get_logger_without_crew_context("startup")

_bootstrapped = False


def bootstrap(*, force: bool = False) -> None:
    """Run all one-time startup wiring. No-op on subsequent calls unless *force=True*."""
    global _bootstrapped
    if _bootstrapped and not force:
        return
    if os.getenv("_SIMPPLR_SKIP_BOOTSTRAP") == "1":
        _logger.info("bootstrap_skipped", reason="_SIMPPLR_SKIP_BOOTSTRAP=1")
        _bootstrapped = True
        return
    _sync_environment()
    _load_langfuse_vault()
    _load_redis_vault()
    _bootstrapped = True


def _sync_environment() -> None:
    """Ensure SDK-expected env vars are set from their canonical sources."""
    os.environ.setdefault(
        "LANGFUSE_TRACING_ENVIRONMENT", os.getenv("ENVIRONMENT", "dev")
    )
    for env_key, src_key in [
        ("REDIS_HOST", "redis_host"),
        ("REDIS_PORT", "redis_port"),
        ("REDIS_PASSWORD", "redis_password"),
        ("REDIS_USER", "redis_username"),
        ("REDIS_USE_CLUSTER", "redis_use_cluster"),
    ]:
        val = os.getenv(src_key) or os.getenv(env_key)
        if val and str(val).strip():
            os.environ.setdefault(env_key, str(val).strip())

    ai_config_url = (
        (
            os.getenv("AI_CONFIG_API_BASE_URL")
            or os.getenv("AI_CONFIG_API_URL")
            or os.getenv("ai_config_api_base_url")
            or AI_CONFIG_API_BASE_URL
        )
        .strip()
        .rstrip("/")
    )
    if ai_config_url:
        os.environ.setdefault("AI_CONFIG_API_URL", ai_config_url)


def _load_langfuse_vault() -> None:
    """Load Langfuse API keys from Vault (best-effort)."""
    try:
        from utils.langfuse_retry import wrap_langfuse_vault_loading

        wrap_langfuse_vault_loading()
    except ModuleNotFoundError as e:
        if "ai_infra_python_sdk_vault" in str(e) or "ai_infra_vault" in str(e):
            _logger.warning(
                "vault_sdk_not_installed",
                message="Run uv sync. Skipping Langfuse keys from vault.",
            )
        else:
            raise
    except Exception as e:
        _logger.error(
            "langfuse_vault_unexpected_error",
            error=str(e),
            message="Unexpected error loading Langfuse vault. Langfuse tracing may be disabled.",
        )


def _load_redis_vault() -> None:
    """Load Redis credentials from Vault (best-effort)."""
    try:
        redis_vault = (
            os.getenv("redis_vault_path") or os.getenv("REDIS_VAULT_PATH") or ""
        ).strip()
        if redis_vault:
            os.environ.setdefault("redis_vault_path", redis_vault)
            from db_connections.get_redis_keys import load_redis_keys_from_vault

            load_redis_keys_from_vault(
                vault_path_env="redis_vault_path", use_cache=False
            )
    except ModuleNotFoundError as e:
        if "ai_infra_python_sdk_vault" in str(e) or "ai_infra_vault" in str(e):
            _logger.warning(
                "vault_sdk_not_installed",
                message="Run uv sync. Skipping Redis keys from vault.",
            )
        else:
            raise
    except Exception as e:
        _logger.warning("redis_vault_load_error", error=str(e))
