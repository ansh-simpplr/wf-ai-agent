"""Tests for utils.langfuse_retry — vault loading."""

from __future__ import annotations

import os
from unittest.mock import patch

from utils.langfuse_retry import wrap_langfuse_vault_loading

# ---------------------------------------------------------------------------
# wrap_langfuse_vault_loading
# ---------------------------------------------------------------------------


class TestWrapLangfuseVaultLoading:
    def test_no_vault_path_returns_false(self):
        with patch.dict(os.environ, {}, clear=True):
            assert wrap_langfuse_vault_loading() is False

    @patch("db_connections.get_langfuse_keys.load_langfuse_keys_from_vault")
    def test_success_returns_true(self, mock_load):
        with patch.dict(
            os.environ, {"LANGFUSE_VAULT_PATH": "secret/langfuse"}, clear=True
        ):
            assert wrap_langfuse_vault_loading() is True
        mock_load.assert_called_once()

    @patch(
        "db_connections.get_langfuse_keys.load_langfuse_keys_from_vault",
        side_effect=RuntimeError("vault down"),
    )
    def test_error_returns_false(self, mock_load):
        with patch.dict(
            os.environ, {"LANGFUSE_VAULT_PATH": "secret/langfuse"}, clear=True
        ):
            assert wrap_langfuse_vault_loading() is False
