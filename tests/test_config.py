"""Tests for api.config — runtime configuration and feature flags."""

from __future__ import annotations

from unittest.mock import mock_open, patch

import pytest

from api.config import (
    AgentDefaults,
    get_agent_runtime_config,
    is_rest_api_enabled,
    is_websocket_enabled,
)


class TestGetAgentRuntimeConfig:
    def test_returns_dict(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    rest_api_enabled: true\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            config = get_agent_runtime_config(reload=True)
        assert isinstance(config, dict)
        assert config["endpoints"]["rest_api_enabled"] is True

    def test_missing_section_returns_empty(self):
        yaml_content = "other_config:\n  key: value\n"
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            config = get_agent_runtime_config(reload=True)
        assert config == {}

    def test_caching(self):
        yaml_content = "agent_runtime_config:\n  key: cached\n"
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            first = get_agent_runtime_config(reload=True)
        second = get_agent_runtime_config(reload=False)
        assert first is second


class TestIsRestApiEnabled:
    def test_enabled_true(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    rest_api_enabled: true\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_rest_api_enabled(reload_config=True) is True

    def test_enabled_false(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    rest_api_enabled: false\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_rest_api_enabled(reload_config=True) is False

    def test_enabled_string_true(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    rest_api_enabled: 'true'\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_rest_api_enabled(reload_config=True) is True

    def test_missing_key(self):
        yaml_content = "agent_runtime_config:\n  endpoints: {}\n"
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_rest_api_enabled(reload_config=True) is False


class TestIsWebsocketEnabled:
    def test_enabled(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    websocket_enabled: true\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_websocket_enabled(reload_config=True) is True

    def test_disabled(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    websocket_enabled: false\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_websocket_enabled(reload_config=True) is False


class TestAgentDefaults:
    def test_defaults(self):
        defaults = AgentDefaults()
        assert defaults.default_model == "auto-route"
        assert defaults.default_llm_api == "completions"
        assert defaults.default_max_output_tokens is None

    def test_frozen(self):
        defaults = AgentDefaults()
        with pytest.raises(Exception):
            defaults.default_model = "gpt-4o"


class TestGetAgentDefaults:
    def test_fallback_when_no_registry(self):
        from api.config import get_agent_defaults

        with patch(
            "api.config.AGENT_REGISTRY",
            {},
            create=True,
        ):
            result = get_agent_defaults("nonexistent-crew")
        assert result.default_model == "auto-route"

    def test_from_registry(self):
        from api.config import get_agent_defaults

        mock_agent = type(
            "Agent",
            (),
            {
                "default_model": "gpt-4o",
                "default_llm_api": "responses",
                "default_max_output_tokens": 4096,
            },
        )()
        with patch.dict(
            "ai_agents.AGENT_REGISTRY", {"my-crew": mock_agent}, clear=True
        ):
            result = get_agent_defaults("my-crew")
        assert result.default_model == "gpt-4o"
        assert result.default_llm_api == "responses"
        assert result.default_max_output_tokens == 4096

    def test_non_dict_master_config(self):
        yaml_content = "null\n"
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            config = get_agent_runtime_config(reload=True)
        assert config == {}


class TestIsRestApiEnabledEdgeCases:
    def test_string_yes(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    rest_api_enabled: 'yes'\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_rest_api_enabled(reload_config=True) is True

    def test_string_on(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    rest_api_enabled: 'on'\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_rest_api_enabled(reload_config=True) is True

    def test_non_dict_endpoints(self):
        yaml_content = "agent_runtime_config:\n  endpoints: null\n"
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_rest_api_enabled(reload_config=True) is False

    def test_non_dict_runtime_config(self):
        yaml_content = "agent_runtime_config: null\n"
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            config = get_agent_runtime_config(reload=True)
        assert config == {}


class TestIsWebsocketEnabledEdgeCases:
    def test_string_yes(self):
        yaml_content = (
            "agent_runtime_config:\n  endpoints:\n    websocket_enabled: 'yes'\n"
        )
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_websocket_enabled(reload_config=True) is True

    def test_non_dict_endpoints(self):
        yaml_content = "agent_runtime_config:\n  endpoints: 123\n"
        with patch("builtins.open", mock_open(read_data=yaml_content)):
            assert is_websocket_enabled(reload_config=True) is False
