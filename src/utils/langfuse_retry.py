"""
Langfuse vault loading utilities.
"""

from __future__ import annotations

import os

from utils.logging_config import get_logger_without_crew_context


def wrap_langfuse_vault_loading() -> bool:
    """Load Langfuse keys from Vault. Returns True on success."""
    log = get_logger_without_crew_context("langfuse_vault")

    try:
        langfuse_vault = (
            os.getenv("langfuse_vault_path") or os.getenv("LANGFUSE_VAULT_PATH") or ""
        ).strip()

        if not langfuse_vault:
            log.info(
                "langfuse_vault_not_configured",
                message="LANGFUSE_VAULT_PATH not set, skipping vault loading",
            )
            return False

        from db_connections.get_langfuse_keys import load_langfuse_keys_from_vault

        load_langfuse_keys_from_vault(
            vault_path_env="LANGFUSE_VAULT_PATH", use_cache=False
        )
        log.info(
            "langfuse_keys_loaded",
            message="Successfully loaded Langfuse keys from vault",
        )
        return True

    except Exception as e:
        log.error(
            "langfuse_vault_load_error",
            error=str(e),
            error_type=type(e).__name__,
            message="Failed to load Langfuse keys from vault. Tracing may be disabled.",
        )
        return False
