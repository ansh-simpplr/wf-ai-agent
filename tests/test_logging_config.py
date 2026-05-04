"""Tests for utils.logging_config — event models, LoggableModel, make_end_payload, configure_logging."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

from utils.logging_config import (
    AgentRunEndEvent,
    AgentRunStartEvent,
    CrewRunEndEvent,
    CrewRunStartEvent,
    DatabaseEndEvent,
    DatabaseStartEvent,
    ErrorEvent,
    LogEventContext,
    MemoryLoadEndEvent,
    MemoryLoadStartEvent,
    MemorySaveEndEvent,
    MemorySaveStartEvent,
    MemorySearchEndEvent,
    MemorySearchStartEvent,
    configure_logging,
    get_logger,
    get_logger_without_context,
    get_logger_without_crew_context,
    make_end_payload,
)
from utils.logging_config.constants import (
    DEFAULT_LOG_LEVEL,
    EVENT_PHASE_END,
    EVENT_PHASE_START,
    LOG_SENTINEL_UNSET,
    STATUS_FAILURE,
    STATUS_SUCCESS,
    VALID_LOG_LEVELS,
)


class TestConstants:
    def test_phases(self):
        assert EVENT_PHASE_START == "start"
        assert EVENT_PHASE_END == "end"

    def test_statuses(self):
        assert STATUS_SUCCESS == "success"
        assert STATUS_FAILURE == "failure"

    def test_sentinel(self):
        assert LOG_SENTINEL_UNSET == "-"

    def test_valid_levels(self):
        assert "DEBUG" in VALID_LOG_LEVELS
        assert "INFO" in VALID_LOG_LEVELS
        assert "WARNING" in VALID_LOG_LEVELS
        assert "ERROR" in VALID_LOG_LEVELS

    def test_default_level(self):
        assert DEFAULT_LOG_LEVEL == "INFO"


class TestLogEventContext:
    def test_creation(self):
        ctx = LogEventContext(
            tenant_id="t1",
            service_name="svc",
            agent_id="a1",
            session_id="s1",
            user_id="u1",
            component="test",
        )
        assert ctx.tenant_id == "t1"
        assert ctx.component == "test"

    def test_to_log_dict_excludes_none(self):
        ctx = LogEventContext(
            tenant_id="t1",
            service_name="svc",
            agent_id="a1",
            session_id="s1",
        )
        d = ctx.to_log_dict()
        assert "user_id" not in d
        assert "component" not in d
        assert d["tenant_id"] == "t1"

    def test_to_log_dict_excludes_sentinel(self):
        ctx = LogEventContext(
            tenant_id="-",
            service_name="svc",
            agent_id="a1",
            session_id="s1",
        )
        d = ctx.to_log_dict()
        assert "tenant_id" not in d

    def test_extra_forbidden(self):
        with pytest.raises(Exception):
            LogEventContext(
                tenant_id="t",
                service_name="s",
                agent_id="a",
                session_id="s",
                extra_field="nope",
            )


class TestAgentRunEvents:
    def test_start_event_defaults(self):
        evt = AgentRunStartEvent(
            tenant_id="t1", service_name="svc", agent_id="a1", session_id="s1"
        )
        assert evt.event == "agent_run"
        assert evt.event_phase == "start"
        assert evt.operation is None

    def test_end_event(self):
        evt = AgentRunEndEvent(
            tenant_id="t1",
            service_name="svc",
            agent_id="a1",
            session_id="s1",
            status="success",
            duration_ms=1234,
        )
        assert evt.status == "success"
        assert evt.duration_ms == 1234
        assert evt.error_type is None

    def test_crew_run_aliases(self):
        assert CrewRunStartEvent is AgentRunStartEvent
        assert CrewRunEndEvent is AgentRunEndEvent


class TestDatabaseEvents:
    def test_start(self):
        evt = DatabaseStartEvent(
            event="redis_connect",
            operation="connect",
        )
        assert evt.event == "redis_connect"
        assert evt.event_phase == "start"

    def test_end(self):
        evt = DatabaseEndEvent(
            event="redis_close",
            status="success",
            duration_ms=50,
            operation="close",
            mode="standalone",
        )
        assert evt.status == "success"
        assert evt.mode == "standalone"


class TestMemoryEvents:
    def test_load_start(self):
        evt = MemoryLoadStartEvent()
        assert evt.event == "memory_load"
        assert evt.event_phase == "start"

    def test_load_end(self):
        evt = MemoryLoadEndEvent(status="success", duration_ms=100, entry_count=5)
        assert evt.entry_count == 5

    def test_save_start(self):
        evt = MemorySaveStartEvent()
        assert evt.event == "memory_save"

    def test_save_end(self):
        evt = MemorySaveEndEvent(
            status="failure", duration_ms=200, error_type="IOError"
        )
        assert evt.error_type == "IOError"

    def test_search_start(self):
        evt = MemorySearchStartEvent()
        assert evt.event == "memory_search"

    def test_search_end(self):
        evt = MemorySearchEndEvent(status="success", duration_ms=30, entry_count=10)
        assert evt.entry_count == 10


class TestErrorEvent:
    def test_creation(self):
        evt = ErrorEvent(message="something failed", error_type="ValueError")
        assert evt.event == "error"
        assert evt.message == "something failed"
        assert evt.error_type == "ValueError"
        assert evt.traceback is None


class TestMakeEndPayload:
    def test_agent_run(self):
        start = AgentRunStartEvent(
            tenant_id="t", service_name="s", agent_id="a", session_id="s"
        )
        end = make_end_payload(start, "success", 100, None)
        assert isinstance(end, AgentRunEndEvent)
        assert end.status == "success"
        assert end.duration_ms == 100

    def test_database(self):
        start = DatabaseStartEvent(event="redis_connect", operation="connect")
        end = make_end_payload(start, "failure", 50, "TimeoutError")
        assert isinstance(end, DatabaseEndEvent)
        assert end.error_type == "TimeoutError"
        assert end.operation == "connect"

    def test_memory_load(self):
        start = MemoryLoadStartEvent()
        end = make_end_payload(start, "success", 200, None)
        assert isinstance(end, MemoryLoadEndEvent)

    def test_memory_save(self):
        start = MemorySaveStartEvent()
        end = make_end_payload(start, "failure", 300, "IOError")
        assert isinstance(end, MemorySaveEndEvent)

    def test_memory_search(self):
        start = MemorySearchStartEvent()
        end = make_end_payload(start, "success", 25, None)
        assert isinstance(end, MemorySearchEndEvent)

    def test_unknown_type_raises(self):
        with pytest.raises(TypeError, match="Unknown start event"):
            make_end_payload(MagicMock(), "success", 0, None)


class TestEventSpan:
    def test_success_span(self):
        from utils.logging_config.config import event_span

        log = MagicMock()
        start = AgentRunStartEvent(
            tenant_id="t", service_name="s", agent_id="a", session_id="s"
        )
        with event_span(log, start):
            pass

    def test_failure_span(self):
        from utils.logging_config.config import event_span

        log = MagicMock()
        start = AgentRunStartEvent(
            tenant_id="t", service_name="s", agent_id="a", session_id="s"
        )
        with pytest.raises(ValueError):
            with event_span(log, start):
                raise ValueError("boom")


class TestConfigureLogging:
    def test_configure_default(self):
        with patch("utils.logging_config.configure_structlog") as mock_cfg:
            configure_logging()
        mock_cfg.assert_called_once()

    def test_configure_with_level(self):
        with patch("utils.logging_config.configure_structlog") as mock_cfg:
            configure_logging(level="DEBUG")
        mock_cfg.assert_called_once_with(json_logs=True, log_level="DEBUG")

    def test_env_level(self):
        with (
            patch.dict(os.environ, {"AI_INFRA_LOG_LEVEL": "WARNING"}, clear=True),
            patch("utils.logging_config.configure_structlog") as mock_cfg,
        ):
            configure_logging()
        mock_cfg.assert_called_once_with(json_logs=True, log_level="WARNING")


class TestGetLogger:
    def test_with_context(self):
        with patch("utils.logging_config.get_structlog_logger") as mock_get:
            get_logger(
                "test",
                tenant_id="t",
                service_name="s",
                agent_id="a",
                session_id="ss",
            )
        mock_get.assert_called_once()

    def test_without_context(self):
        with patch("utils.logging_config.get_logger_without_context") as mock_get:
            get_logger("test")
        mock_get.assert_called_once_with("test")

    def test_aliases(self):
        assert get_logger_without_crew_context is get_logger_without_context
