"""Tests for project-level agent registry wiring (ai_agents/__init__.py).

Core discovery logic (filesystem walking, meta.yaml validation, duplicate
detection) is tested in simpplr-agent-runtime's test_discovery.py.
This file only tests project-specific wiring: get_agent() and AGENT_REGISTRY.
"""

from __future__ import annotations

import pathlib
from unittest.mock import patch

import pytest

from ai_agents import AGENT_REGISTRY, get_agent
from ai_agents.discovery_constants import AGENTS_ROOT


class TestGetAgent:
    def test_found(self):
        mock_agent = object()
        with patch.dict(AGENT_REGISTRY, {"my-agent": mock_agent}):
            assert get_agent("my-agent") is mock_agent

    def test_not_found(self):
        with patch.dict(AGENT_REGISTRY, {}, clear=True):
            with pytest.raises(KeyError):
                get_agent("nonexistent")


class TestDiscoveryConstants:
    def test_agents_root_is_path(self):
        assert isinstance(AGENTS_ROOT, pathlib.Path)
