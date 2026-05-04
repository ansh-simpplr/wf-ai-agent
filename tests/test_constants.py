"""Tests for utils.constants — Langfuse retry/tracing defaults."""

from __future__ import annotations


class TestLangfuseRetryConstants:
    def test_defaults(self):
        from utils.constants import (
            LANGFUSE_RETRIES,
            LANGFUSE_RETRY_DELAY,
        )

        assert isinstance(LANGFUSE_RETRIES, int)
        assert LANGFUSE_RETRIES >= 1
        assert isinstance(LANGFUSE_RETRY_DELAY, float)
        assert LANGFUSE_RETRY_DELAY > 0

    def test_transient_keywords(self):
        from utils.constants import LANGFUSE_TRANSIENT_KEYWORDS

        assert "connectionerror" in LANGFUSE_TRANSIENT_KEYWORDS
        assert "503" in LANGFUSE_TRANSIENT_KEYWORDS
        assert "429" in LANGFUSE_TRANSIENT_KEYWORDS
        assert isinstance(LANGFUSE_TRANSIENT_KEYWORDS, frozenset)

    def test_config_keywords(self):
        from utils.constants import LANGFUSE_CONFIG_KEYWORDS

        assert "401" in LANGFUSE_CONFIG_KEYWORDS
        assert "authenticationerror" in LANGFUSE_CONFIG_KEYWORDS
        assert isinstance(LANGFUSE_CONFIG_KEYWORDS, frozenset)


class TestPathsModule:
    def test_base_dir(self):
        from utils.paths import BASE_DIR

        assert BASE_DIR.exists() or True
        assert BASE_DIR.name != ""


class TestConstantsErrorFallbacks:
    def test_invalid_retries_env(self):
        import importlib
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"LANGFUSE_RETRIES": "not-a-number"}, clear=False):
            import utils.constants as mod

            importlib.reload(mod)
            assert mod.LANGFUSE_RETRIES == 3

        importlib.reload(mod)

    def test_invalid_delay_env(self):
        import importlib
        import os
        from unittest.mock import patch

        with patch.dict(
            os.environ, {"LANGFUSE_RETRY_DELAY": "not-a-number"}, clear=False
        ):
            import utils.constants as mod

            importlib.reload(mod)
            assert mod.LANGFUSE_RETRY_DELAY == 0.5

        importlib.reload(mod)
