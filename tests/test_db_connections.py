"""Tests for db_connections — Redis, Mongo, SQL, Vault key loaders."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, mock_open, patch

import pytest

import db_connections.get_mongo_connector as mongo_mod
import db_connections.get_redis_connector as redis_mod
import db_connections.get_sql_connector as sql_mod
from db_connections.get_mongo_connector import (
    MongoNotEnabledError,
    MongoVaultUnavailableError,
    _is_mongo_enabled,
)
from db_connections.get_redis_connector import (
    RedisNotEnabledError,
    RedisVaultUnavailableError,
    _is_redis_enabled,
    _load_redis_credentials_from_vault,
    get_redis_credentials_from_env,
    get_redis_credentials_from_vault,
)
from db_connections.get_sql_connector import (
    SQLNotEnabledError,
    SQLVaultUnavailableError,
    _build_pg_uri_from_secret,
    _is_sql_enabled,
)

# ---------------------------------------------------------------------------
# Langfuse keys loader
# ---------------------------------------------------------------------------


class TestLoadLangfuseKeys:
    def test_missing_vault_path_raises(self):
        from db_connections.get_langfuse_keys import load_langfuse_keys_from_vault

        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="Vault path"):
                load_langfuse_keys_from_vault(vault_path_env="")

    def test_loads_keys_into_env(self):
        from db_connections.get_langfuse_keys import load_langfuse_keys_from_vault

        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {
            "LANGFUSE_SECRET_KEY": "sk-secret",
            "LANGFUSE_PUBLIC_KEY": "pk-public",
            "LANGFUSE_BASE_URL": "http://langfuse.local",
        }
        with (
            patch.dict(
                os.environ,
                {"langfuse_vault_path": "secret/langfuse"},
                clear=True,
            ),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            load_langfuse_keys_from_vault()
            assert os.environ["LANGFUSE_SECRET_KEY"] == "sk-secret"
            assert os.environ["LANGFUSE_PUBLIC_KEY"] == "pk-public"
            assert os.environ["LANGFUSE_HOST"] == "http://langfuse.local"
            assert os.environ["LANGFUSE_BASE_URL"] == "http://langfuse.local"

    def test_empty_secret_raises(self):
        from db_connections.get_langfuse_keys import load_langfuse_keys_from_vault

        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = None
        with (
            patch.dict(
                os.environ,
                {"langfuse_vault_path": "secret/langfuse"},
                clear=True,
            ),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            with pytest.raises(ValueError, match="Could not load"):
                load_langfuse_keys_from_vault()


# ---------------------------------------------------------------------------
# Langfuse keys — alternative key names
# ---------------------------------------------------------------------------


class TestLangfuseKeysAlternativeNames:
    def test_secret_key_lowercase(self):
        from db_connections.get_langfuse_keys import load_langfuse_keys_from_vault

        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {
            "secret_key": "sk",
            "public_key": "pk",
            "base_url": "http://lf",
        }
        with (
            patch.dict(os.environ, {"langfuse_vault_path": "secret/lf"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            load_langfuse_keys_from_vault()
            assert os.environ["LANGFUSE_SECRET_KEY"] == "sk"
            assert os.environ["LANGFUSE_PUBLIC_KEY"] == "pk"
            assert os.environ["LANGFUSE_HOST"] == "http://lf"


# ---------------------------------------------------------------------------
# Redis connector
# ---------------------------------------------------------------------------


class TestRedisIsEnabled:
    def test_enabled(self):
        cfg = {"agent_runtime_config": {"databases": {"redis_enabled": True}}}
        assert _is_redis_enabled(cfg) is True

    def test_disabled(self):
        cfg = {"agent_runtime_config": {"databases": {"redis_enabled": False}}}
        assert _is_redis_enabled(cfg) is False

    def test_missing_key(self):
        assert _is_redis_enabled({"agent_runtime_config": {}}) is False

    def test_empty_config(self):
        assert _is_redis_enabled({}) is False


class TestLoadRedisCredentialsFromVault:
    def test_missing_vault_path(self):
        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(RedisVaultUnavailableError):
                _load_redis_credentials_from_vault()

    @patch("db_connections.get_redis_connector.VaultClient", create=True)
    def test_empty_secret(self, MockVault):
        MockVault.return_value.get_secret.return_value = None
        with patch.dict(os.environ, {"redis_vault_path": "secret/redis"}, clear=True):
            with patch("db_connections.get_redis_connector.VaultClient", MockVault):
                with pytest.raises(RedisVaultUnavailableError):
                    _load_redis_credentials_from_vault()

    def test_valid_secret(self):
        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {
            "host": "redis.host",
            "port": "6380",
            "password": "pass123",
            "username": "admin",
        }
        with (
            patch.dict(os.environ, {"redis_vault_path": "secret/redis"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            creds = _load_redis_credentials_from_vault()
        assert creds["host"] == "redis.host"
        assert creds["port"] == 6380
        assert creds["password"] == "pass123"
        assert creds["username"] == "admin"

    def test_missing_host_raises(self):
        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {"port": "6379"}
        with (
            patch.dict(os.environ, {"redis_vault_path": "secret/redis"}, clear=True),
            patch(
                "db_connections.get_redis_connector.VaultClient",
                mock_vault,
                create=True,
            ),
        ):
            with pytest.raises(RedisVaultUnavailableError):
                _load_redis_credentials_from_vault()


class TestGetRedisCredentialsFromEnv:
    def test_defaults(self):
        with patch.dict(os.environ, {}, clear=True):
            creds = get_redis_credentials_from_env()
        assert creds["redis_host"] == "localhost"
        assert creds["redis_port"] == 6379
        assert creds["redis_username"] == "default"

    def test_from_env(self):
        env = {
            "REDIS_HOST": "myhost",
            "REDIS_PORT": "6380",
            "REDIS_PASSWORD": "secret",
            "REDIS_USER": "admin",
        }
        with patch.dict(os.environ, env, clear=True):
            creds = get_redis_credentials_from_env()
        assert creds["redis_host"] == "myhost"
        assert creds["redis_port"] == 6380
        assert creds["redis_password"] == "secret"
        assert creds["redis_username"] == "admin"

    def test_invalid_port_falls_back(self):
        with patch.dict(os.environ, {"REDIS_PORT": "not-a-number"}, clear=True):
            creds = get_redis_credentials_from_env()
        assert creds["redis_port"] == 6379


class TestGetRedisCredentialsFromVault:
    def test_maps_keys(self):
        vault_creds = {
            "host": "vault-host",
            "port": 6379,
            "password": "pw",
            "username": "usr",
            "cluster": None,
            "key_prefix": None,
        }
        with patch(
            "db_connections.get_redis_connector._load_redis_credentials_from_vault",
            return_value=vault_creds,
        ):
            out = get_redis_credentials_from_vault()
        assert out["redis_host"] == "vault-host"
        assert out["redis_port"] == 6379
        assert out["redis_username"] == "usr"
        assert "redis_password" in out


class TestRedisExceptions:
    def test_not_enabled_error(self):
        exc = RedisNotEnabledError("disabled")
        assert str(exc) == "disabled"

    def test_vault_unavailable_error(self):
        exc = RedisVaultUnavailableError("no path")
        assert exc.message == "no path"


# ---------------------------------------------------------------------------
# Redis connector — _get_connection / get_redis_connector
# ---------------------------------------------------------------------------


class TestRedisGetConnection:
    def setup_method(self):
        redis_mod._redis_connection = None

    def teardown_method(self):
        redis_mod._redis_connection = None

    def test_not_enabled_raises(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    redis_enabled: false\n"
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            with pytest.raises(RedisNotEnabledError):
                redis_mod._get_connection()

    def test_success(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    redis_enabled: true\n"
        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {
            "host": "redis.test",
            "port": "6379",
            "password": "pw",
            "username": "u",
        }
        mock_conn = MagicMock()
        mock_redis_conn = MagicMock()
        mock_redis_conn.initialize_from_vault.return_value = mock_conn

        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch.dict(os.environ, {"redis_vault_path": "secret/redis"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
            patch.dict(
                "sys.modules",
                {
                    "ai_infra_python_sdk_core": MagicMock(),
                    "ai_infra_python_sdk_core.ai_infra": MagicMock(),
                    "ai_infra_python_sdk_core.ai_infra.connections": MagicMock(
                        RedisConnection=mock_redis_conn
                    ),
                },
            ),
        ):
            conn = redis_mod._get_connection()
        assert conn is mock_conn

    def test_caches_connection(self):
        mock_conn = MagicMock()
        redis_mod._redis_connection = mock_conn
        assert redis_mod._get_connection() is mock_conn


class TestGetRedisConnector:
    def test_delegates_to_get_connection(self):
        mock_conn = MagicMock()
        redis_mod._redis_connection = mock_conn
        assert redis_mod.get_redis_connector() is mock_conn
        redis_mod._redis_connection = None


# ---------------------------------------------------------------------------
# Redis keys — alternative key names and defaults
# ---------------------------------------------------------------------------


class TestRedisKeysAlternativeNames:
    def test_url_key(self):
        from db_connections.get_redis_keys import load_redis_keys_from_vault

        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {
            "url": "redis.host.alt",
            "REDIS_CLOUD_PORT": "6381",
            "REDIS_CLOUD_PASSWORD": "pw",
        }
        with (
            patch.dict(os.environ, {"redis_vault_path": "secret/redis"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            load_redis_keys_from_vault()
            assert os.environ["redis_host"] == "redis.host.alt"


# ---------------------------------------------------------------------------
# Redis keys loader
# ---------------------------------------------------------------------------


class TestLoadRedisKeys:
    def test_missing_vault_path_raises(self):
        from db_connections.get_redis_keys import load_redis_keys_from_vault

        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="Vault path"):
                load_redis_keys_from_vault(vault_path_env="")

    def test_loads_keys_into_env(self):
        from db_connections.get_redis_keys import load_redis_keys_from_vault

        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {
            "host": "redis.prod",
            "REDIS_CLOUD_PORT": "6380",
            "REDIS_CLOUD_PASSWORD": "rpw",
            "username": "ruser",
        }
        with (
            patch.dict(
                os.environ,
                {"redis_vault_path": "secret/redis"},
                clear=True,
            ),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            load_redis_keys_from_vault()
            assert os.environ["redis_host"] == "redis.prod"
            assert os.environ["redis_port"] == "6380"
            assert os.environ["redis_password"] == "rpw"
            assert os.environ["redis_username"] == "ruser"

    def test_empty_secret_raises(self):
        from db_connections.get_redis_keys import load_redis_keys_from_vault

        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = None
        with (
            patch.dict(
                os.environ,
                {"redis_vault_path": "secret/redis"},
                clear=True,
            ),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            with pytest.raises(ValueError, match="Could not load"):
                load_redis_keys_from_vault()


# ---------------------------------------------------------------------------
# Mongo connector
# ---------------------------------------------------------------------------


class TestMongoIsEnabled:
    def test_enabled(self):
        cfg = {"agent_runtime_config": {"databases": {"mongo_enabled": True}}}
        assert _is_mongo_enabled(cfg) is True

    def test_disabled(self):
        cfg = {"agent_runtime_config": {"databases": {"mongo_enabled": False}}}
        assert _is_mongo_enabled(cfg) is False

    def test_missing(self):
        assert _is_mongo_enabled({}) is False


class TestMongoExceptions:
    def test_not_enabled(self):
        exc = MongoNotEnabledError("disabled")
        assert str(exc) == "disabled"

    def test_vault_unavailable(self):
        exc = MongoVaultUnavailableError("no vault")
        assert exc.message == "no vault"


# ---------------------------------------------------------------------------
# Mongo connector — _get_connection / get_mongo_connector
# ---------------------------------------------------------------------------


class TestMongoGetConnection:
    def setup_method(self):
        mongo_mod._mongo_connection = None

    def teardown_method(self):
        mongo_mod._mongo_connection = None

    def test_not_enabled_raises(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    mongo_enabled: false\n"
        mock_vault = MagicMock()
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            with pytest.raises(MongoNotEnabledError):
                mongo_mod._get_connection()

    def test_no_vault_path_raises(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    mongo_enabled: true\n"
        mock_vault = MagicMock()
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch.dict(os.environ, {}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            with pytest.raises(MongoVaultUnavailableError):
                mongo_mod._get_connection()

    def test_empty_secret_raises(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    mongo_enabled: true\n"
        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = None
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch.dict(os.environ, {"MONGO_VAULT_PATH": "secret/mongo"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            with pytest.raises(MongoVaultUnavailableError):
                mongo_mod._get_connection()

    def test_success(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    mongo_enabled: true\n"
        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {
            "host": "mongodb://DB_USER_NAME:DB_PASSWORD@mongo.test",
            "username": "admin",
            "password": "pw",
            "database": "mydb",
        }
        mock_mongo_conn = MagicMock()
        mock_result = MagicMock()
        mock_mongo_conn.initialize_from_vault.return_value = mock_result
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch.dict(os.environ, {"MONGO_VAULT_PATH": "secret/mongo"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
            patch.dict(
                "sys.modules",
                {
                    "ai_infra_mongodb": MagicMock(),
                    "ai_infra_mongodb.connections": MagicMock(
                        MongoDBConnection=mock_mongo_conn
                    ),
                },
            ),
        ):
            conn = mongo_mod._get_connection()
        assert conn is mock_result

    def test_caches_connection(self):
        mock_conn = MagicMock()
        mongo_mod._mongo_connection = mock_conn
        mock_vault = MagicMock()
        with patch("ai_infra_vault.vault_client.VaultClient", mock_vault):
            assert mongo_mod._get_connection() is mock_conn


class TestGetMongoConnector:
    def test_delegates(self):
        mock_conn = MagicMock()
        mongo_mod._mongo_connection = mock_conn
        mock_vault = MagicMock()
        with patch("ai_infra_vault.vault_client.VaultClient", mock_vault):
            assert mongo_mod.get_mongo_connector() is mock_conn
        mongo_mod._mongo_connection = None


# ---------------------------------------------------------------------------
# SQL connector
# ---------------------------------------------------------------------------


class TestSqlIsEnabled:
    def test_enabled(self):
        cfg = {"agent_runtime_config": {"databases": {"sql_enabled": True}}}
        assert _is_sql_enabled(cfg) is True

    def test_disabled(self):
        cfg = {"agent_runtime_config": {"databases": {"sql_enabled": False}}}
        assert _is_sql_enabled(cfg) is False

    def test_missing(self):
        assert _is_sql_enabled({}) is False


class TestBuildPgUri:
    def test_full_uri(self):
        secret = {
            "host": "pg.host",
            "port": "5432",
            "user": "admin",
            "password": "s3cret",
            "dbname": "mydb",
        }
        uri = _build_pg_uri_from_secret(secret)
        assert uri is not None
        assert uri.startswith("postgresql://")
        assert "admin" in uri
        assert "pg.host" in uri
        assert "mydb" in uri

    def test_host_only(self):
        uri = _build_pg_uri_from_secret({"host": "pg.host"})
        assert uri == "postgresql://pg.host"

    def test_missing_host_returns_none(self):
        assert _build_pg_uri_from_secret({}) is None

    def test_special_chars_in_password(self):
        secret = {"host": "h", "user": "u", "password": "p@ss/word"}
        uri = _build_pg_uri_from_secret(secret)
        assert uri is not None
        assert "p%40ss%2Fword" in uri

    def test_with_postgres_keys(self):
        secret = {
            "POSTGRES_HOST": "pg2.host",
            "POSTGRES_PORT": "5433",
            "POSTGRES_USER": "root",
            "POSTGRES_PASSWORD": "pw",
            "POSTGRES_DB": "appdb",
        }
        uri = _build_pg_uri_from_secret(secret)
        assert uri is not None
        assert "pg2.host" in uri
        assert "5433" in uri
        assert "appdb" in uri


class TestSqlExceptions:
    def test_not_enabled(self):
        exc = SQLNotEnabledError("disabled")
        assert str(exc) == "disabled"

    def test_vault_unavailable(self):
        exc = SQLVaultUnavailableError("no vault")
        assert exc.message == "no vault"


# ---------------------------------------------------------------------------
# SQL connector — _get_connection / get_sql_connector
# ---------------------------------------------------------------------------


class TestSqlGetConnection:
    def setup_method(self):
        sql_mod._sql_connection = None

    def teardown_method(self):
        sql_mod._sql_connection = None

    def test_not_enabled_raises(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    sql_enabled: false\n"
        mock_vault = MagicMock()
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            with pytest.raises(SQLNotEnabledError):
                sql_mod._get_connection()

    def test_no_vault_path_raises(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    sql_enabled: true\n"
        mock_vault = MagicMock()
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch.dict(os.environ, {}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            with pytest.raises(SQLVaultUnavailableError):
                sql_mod._get_connection()

    def test_empty_secret_raises(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    sql_enabled: true\n"
        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = None
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch.dict(os.environ, {"SQL_VAULT_PATH": "secret/pg"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            with pytest.raises(SQLVaultUnavailableError):
                sql_mod._get_connection()

    def test_no_uri_and_no_host_raises(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    sql_enabled: true\n"
        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {"port": "5432"}
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch.dict(os.environ, {"SQL_VAULT_PATH": "secret/pg"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
        ):
            with pytest.raises(SQLVaultUnavailableError):
                sql_mod._get_connection()

    def test_success_with_connection_uri(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    sql_enabled: true\n"
        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {
            "connection_uri": "postgresql://u:p@h:5432/db",
            "dbname": "mydb",
        }
        mock_pg_conn = MagicMock()
        mock_result = MagicMock()
        mock_pg_conn.initialize_from_vault.return_value = mock_result
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch.dict(os.environ, {"SQL_VAULT_PATH": "secret/pg"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
            patch.dict(
                "sys.modules",
                {
                    "ai_infra_postgresql": MagicMock(),
                    "ai_infra_postgresql.connections": MagicMock(
                        PostgreSQLConnection=mock_pg_conn
                    ),
                },
            ),
        ):
            conn = sql_mod._get_connection()
        assert conn is mock_result

    def test_success_with_built_uri(self):
        yaml_content = "agent_runtime_config:\n  databases:\n    sql_enabled: true\n"
        mock_vault = MagicMock()
        mock_vault.return_value.get_secret.return_value = {
            "host": "pg.host",
            "port": "5432",
            "user": "admin",
            "password": "pw",
            "dbname": "mydb",
        }
        mock_pg_conn = MagicMock()
        mock_result = MagicMock()
        mock_pg_conn.initialize_from_vault.return_value = mock_result
        with (
            patch("builtins.open", mock_open(read_data=yaml_content)),
            patch.dict(os.environ, {"SQL_VAULT_PATH": "secret/pg"}, clear=True),
            patch("ai_infra_vault.vault_client.VaultClient", mock_vault),
            patch.dict(
                "sys.modules",
                {
                    "ai_infra_postgresql": MagicMock(),
                    "ai_infra_postgresql.connections": MagicMock(
                        PostgreSQLConnection=mock_pg_conn
                    ),
                },
            ),
        ):
            conn = sql_mod._get_connection()
        assert conn is mock_result

    def test_caches_connection(self):
        mock_conn = MagicMock()
        sql_mod._sql_connection = mock_conn
        mock_vault = MagicMock()
        with patch("ai_infra_vault.vault_client.VaultClient", mock_vault):
            assert sql_mod._get_connection() is mock_conn


class TestGetSqlConnector:
    def test_delegates(self):
        mock_conn = MagicMock()
        sql_mod._sql_connection = mock_conn
        mock_vault = MagicMock()
        with patch("ai_infra_vault.vault_client.VaultClient", mock_vault):
            assert sql_mod.get_sql_connector() is mock_conn
        sql_mod._sql_connection = None
