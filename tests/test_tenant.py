"""Tests for api.tenant — tenant validation and connection management."""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import api.tenant as tenant_mod
from api.tenant import (
    TenantConfigUnavailableError,
    _ai_config_base_url_or_none,
    _get_redis_credentials,
)


class TestAiConfigBaseUrlOrNone:
    def test_from_env(self):
        with patch.dict(
            os.environ, {"AI_CONFIG_API_BASE_URL": "  http://config.svc/  "}, clear=True
        ):
            assert _ai_config_base_url_or_none() == "http://config.svc"

    def test_fallback_to_ai_config_url(self):
        with patch.dict(
            os.environ, {"AI_CONFIG_API_URL": "http://fallback.svc"}, clear=True
        ):
            assert _ai_config_base_url_or_none() == "http://fallback.svc"

    def test_strips_trailing_slash(self):
        with patch.dict(
            os.environ,
            {"AI_CONFIG_API_BASE_URL": "http://config.svc/v1/"},
            clear=True,
        ):
            assert _ai_config_base_url_or_none() == "http://config.svc/v1"

    def test_returns_constant_when_env_unset(self):
        with patch.dict(os.environ, {}, clear=True):
            result = _ai_config_base_url_or_none()
            assert result is not None
            assert isinstance(result, str)


class TestTenantConfigUnavailableError:
    def test_default_message(self):
        exc = TenantConfigUnavailableError()
        assert "unavailable" in exc.message.lower()

    def test_custom_message(self):
        exc = TenantConfigUnavailableError("SDK missing")
        assert exc.message == "SDK missing"
        assert str(exc) == "SDK missing"


class TestGetRedisCredentials:
    @patch(
        "db_connections.get_redis_connector.get_redis_credentials_from_vault",
        return_value={"redis_host": "vault-host"},
    )
    def test_vault_path(self, mock_vault):
        creds = _get_redis_credentials()
        assert creds == {"redis_host": "vault-host"}
        mock_vault.assert_called_once()

    @patch(
        "db_connections.get_redis_connector.get_redis_credentials_from_env",
        return_value={"redis_host": "env-host"},
    )
    @patch(
        "db_connections.get_redis_connector.get_redis_credentials_from_vault",
        side_effect=__import__(
            "db_connections.get_redis_connector",
            fromlist=["RedisVaultUnavailableError"],
        ).RedisVaultUnavailableError("no vault"),
    )
    def test_env_fallback(self, mock_vault, mock_env):
        creds = _get_redis_credentials()
        assert creds == {"redis_host": "env-host"}


class TestGetConnection:
    def setup_method(self):
        tenant_mod._connection = None

    def teardown_method(self):
        tenant_mod._connection = None

    def test_raises_when_sdk_missing(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch(
                "builtins.__import__",
                side_effect=ModuleNotFoundError("ai_infra_python_sdk_agent_config"),
            ),
        ):
            with pytest.raises(TenantConfigUnavailableError):
                tenant_mod._get_connection()

    @patch("api.tenant._get_redis_credentials", return_value={"redis_host": "h"})
    @patch("api.tenant._ai_config_base_url_or_none", return_value="http://cfg")
    def test_initializes_connection(self, mock_url, mock_creds):
        mock_conn_class = MagicMock()
        mock_conn_instance = MagicMock()
        mock_conn_class.initialize_from_vault.return_value = mock_conn_instance

        with patch.dict(
            "sys.modules",
            {
                "ai_infra_python_sdk_agent_config": MagicMock(
                    AgentConfigConnection=mock_conn_class
                )
            },
        ):
            conn = tenant_mod._get_connection()
        assert conn is mock_conn_instance


class TestTenantExists:
    @pytest.mark.asyncio
    async def test_returns_true(self):
        mock_conn = MagicMock()
        mock_conn.client.get_config = AsyncMock(return_value={"enabled": True})
        with patch("api.tenant._get_connection", return_value=mock_conn):
            result = await tenant_mod.tenant_exists("tid-1", "feature-1")
        assert result is True

    @pytest.mark.asyncio
    async def test_returns_false(self):
        mock_conn = MagicMock()
        mock_conn.client.get_config = AsyncMock(return_value=None)
        with patch("api.tenant._get_connection", return_value=mock_conn):
            result = await tenant_mod.tenant_exists("tid-1", "feature-1")
        assert result is False
