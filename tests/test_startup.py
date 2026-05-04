"""Tests for api.startup — bootstrap and infrastructure wiring."""

from __future__ import annotations

import os
from unittest.mock import patch

import api.startup as startup_mod


class TestBootstrap:
    def setup_method(self):
        startup_mod._bootstrapped = False

    def teardown_method(self):
        startup_mod._bootstrapped = False

    def test_skip_via_env(self):
        with patch.dict(os.environ, {"_SIMPPLR_SKIP_BOOTSTRAP": "1"}, clear=False):
            startup_mod.bootstrap()
        assert startup_mod._bootstrapped is True

    @patch("api.startup._load_redis_vault")
    @patch("api.startup._load_langfuse_vault")
    @patch("api.startup._sync_environment")
    def test_runs_all_steps(self, mock_sync, mock_lf, mock_redis):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("_SIMPPLR_SKIP_BOOTSTRAP", None)
            startup_mod.bootstrap()
        mock_sync.assert_called_once()
        mock_lf.assert_called_once()
        mock_redis.assert_called_once()
        assert startup_mod._bootstrapped is True

    @patch("api.startup._load_redis_vault")
    @patch("api.startup._load_langfuse_vault")
    @patch("api.startup._sync_environment")
    def test_noop_on_subsequent_call(self, mock_sync, mock_lf, mock_redis):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("_SIMPPLR_SKIP_BOOTSTRAP", None)
            startup_mod.bootstrap()
            startup_mod.bootstrap()
        assert mock_sync.call_count == 1

    @patch("api.startup._load_redis_vault")
    @patch("api.startup._load_langfuse_vault")
    @patch("api.startup._sync_environment")
    def test_force_reruns(self, mock_sync, mock_lf, mock_redis):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("_SIMPPLR_SKIP_BOOTSTRAP", None)
            startup_mod.bootstrap()
            startup_mod.bootstrap(force=True)
        assert mock_sync.call_count == 2


class TestSyncEnvironment:
    def test_sets_tracing_env_default(self):
        env = {}
        with patch.dict(os.environ, env, clear=True):
            os.environ["ENVIRONMENT"] = "perf"
            startup_mod._sync_environment()
            assert os.environ.get("LANGFUSE_TRACING_ENVIRONMENT") == "perf"

    def test_propagates_redis_env_vars(self):
        env = {
            "redis_host": "myhost",
            "redis_port": "6380",
        }
        with patch.dict(os.environ, env, clear=True):
            startup_mod._sync_environment()
            assert os.environ.get("REDIS_HOST") == "myhost"
            assert os.environ.get("REDIS_PORT") == "6380"

    def test_ai_config_url_normalized(self):
        with patch.dict(
            os.environ,
            {"AI_CONFIG_API_BASE_URL": "  http://config.svc/  "},
            clear=True,
        ):
            startup_mod._sync_environment()
            assert os.environ.get("AI_CONFIG_API_URL") == "http://config.svc"


class TestLoadLangfuseVault:
    @patch("utils.langfuse_retry.wrap_langfuse_vault_loading")
    def test_calls_wrapper(self, mock_wrap):
        startup_mod._load_langfuse_vault()
        mock_wrap.assert_called_once()

    @patch(
        "utils.langfuse_retry.wrap_langfuse_vault_loading",
        side_effect=ModuleNotFoundError("ai_infra_python_sdk_vault"),
    )
    def test_handles_missing_vault_sdk(self, _mock):
        startup_mod._load_langfuse_vault()

    @patch(
        "utils.langfuse_retry.wrap_langfuse_vault_loading",
        side_effect=ModuleNotFoundError("some_other_module"),
    )
    def test_reraises_unrelated_module_error(self, _mock):
        import pytest as _pytest

        with _pytest.raises(ModuleNotFoundError, match="some_other_module"):
            startup_mod._load_langfuse_vault()


class TestLoadRedisVault:
    def test_skips_when_no_vault_path(self):
        with patch.dict(os.environ, {}, clear=True):
            startup_mod._load_redis_vault()

    @patch("db_connections.get_redis_keys.load_redis_keys_from_vault")
    def test_calls_vault_loader(self, mock_load):
        with patch.dict(os.environ, {"redis_vault_path": "secret/redis"}, clear=True):
            startup_mod._load_redis_vault()
        mock_load.assert_called_once_with(
            vault_path_env="redis_vault_path", use_cache=False
        )

    def test_handles_missing_vault_sdk(self):
        with patch.dict(os.environ, {"redis_vault_path": "secret/redis"}, clear=True):
            with patch(
                "db_connections.get_redis_keys.load_redis_keys_from_vault",
                side_effect=ModuleNotFoundError("ai_infra_python_sdk_vault"),
            ):
                startup_mod._load_redis_vault()

    def test_handles_generic_error(self):
        with patch.dict(os.environ, {"redis_vault_path": "secret/redis"}, clear=True):
            with patch(
                "db_connections.get_redis_keys.load_redis_keys_from_vault",
                side_effect=RuntimeError("vault down"),
            ):
                startup_mod._load_redis_vault()
