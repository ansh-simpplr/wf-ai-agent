"""Tests for api.observability.pipeline — PipelineContext, helpers, dependencies, WS lifecycle."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.constants import ServiceConfig
from api.observability.pipeline import (
    _CONFIG_FETCH_SPAN_NAME,
    _PROMPT_FETCH_SPAN_NAME,
    _ROOT_SPAN_NAME,
    PipelineContext,
    RequestView,
    _build_metadata,
    _build_tags,
    create_pipeline_dependencies,
    get_agent_configs,
    trace_ws_lifecycle,
)

# ---------------------------------------------------------------------------
# Span name constants
# ---------------------------------------------------------------------------


class TestSpanNameConstants:
    def test_root_span_name(self):
        assert _ROOT_SPAN_NAME == "AgentRequest"

    def test_config_fetch_span_name(self):
        assert _CONFIG_FETCH_SPAN_NAME == "AgentConfigFetch"

    def test_prompt_fetch_span_name(self):
        assert _PROMPT_FETCH_SPAN_NAME == "PromptFetch"


# ---------------------------------------------------------------------------
# PipelineContext
# ---------------------------------------------------------------------------


class TestPipelineContext:
    def test_creation(self):
        ctx = PipelineContext(
            smtip_tid="t1",
            smtip_feature="f1",
            user_id="u1",
            session_id="s1",
            trace_id="tr1",
            trace_name="test-app",
            all_tags=["t1", "f1"],
            metadata={"key": "val"},
        )
        assert ctx.smtip_tid == "t1"
        assert ctx.correlation_id == ""
        assert ctx.user_input == ""
        assert ctx.handler_output == ""
        assert ctx.root_obs is None
        assert ctx.start_time == 0.0

    def test_with_optional_fields(self):
        ctx = PipelineContext(
            smtip_tid="t1",
            smtip_feature="f1",
            user_id="u1",
            session_id="s1",
            trace_id="tr1",
            trace_name="app",
            all_tags=[],
            metadata={},
            correlation_id="corr-1",
            user_input="hello",
            start_time=12345.0,
        )
        assert ctx.correlation_id == "corr-1"
        assert ctx.user_input == "hello"
        assert ctx.start_time == 12345.0


# ---------------------------------------------------------------------------
# get_agent_configs
# ---------------------------------------------------------------------------


class TestGetAgentConfigs:
    @pytest.mark.asyncio
    async def test_calls_connection(self):
        mock_conn = MagicMock()
        mock_conn.client.get_config = AsyncMock(return_value={"enabled": True})
        with patch(
            "api.observability.pipeline._get_connection", return_value=mock_conn
        ):
            result = await get_agent_configs("  tid  ", "  feat  ")
        assert result == {"enabled": True}
        mock_conn.client.get_config.assert_awaited_once_with("tid", "feat")

    @pytest.mark.asyncio
    async def test_strips_whitespace(self):
        mock_conn = MagicMock()
        mock_conn.client.get_config = AsyncMock(return_value=None)
        with patch(
            "api.observability.pipeline._get_connection", return_value=mock_conn
        ):
            await get_agent_configs("  ", "")
        mock_conn.client.get_config.assert_awaited_once_with("", "")


# ---------------------------------------------------------------------------
# _build_tags
# ---------------------------------------------------------------------------


class TestBuildTags:
    _SVC = ServiceConfig(
        application_name="test-app",
        trace_type="app",
        service_id="svc-1",
        service_name="test-svc",
        service_description="desc",
        service_framework="crewai",
        service_tools=[],
        service_url="http://localhost",
        service_team="ai",
        region="us-east-1",
        environment="dev",
    )

    def test_returns_three_enumerable_labels(self):
        """Tags are enumerable categorical only — not built from request data."""
        tags = _build_tags(svc=self._SVC, agent_framework=None)
        assert tags == ["app", "crewai", "dev"]

    def test_agent_framework_overrides_service_framework(self):
        tags = _build_tags(svc=self._SVC, agent_framework="openai-sdk")
        assert tags == ["app", "openai-sdk", "dev"]

    def test_unknown_fallback_for_blank_inputs(self):
        svc = ServiceConfig(
            application_name="app",
            trace_type="",
            service_id="svc",
            service_name="svc",
            service_description="",
            service_framework="",
            service_tools=[],
            service_url="",
            service_team="",
            region="",
            environment="",
        )
        tags = _build_tags(svc=svc, agent_framework=None)
        assert tags == ["app", "unknown", "unknown"]


# ---------------------------------------------------------------------------
# _build_metadata
# ---------------------------------------------------------------------------


class TestBuildMetadata:
    _SVC = ServiceConfig(
        application_name="app",
        trace_type="app",
        service_id="svc-1",
        service_name="test-svc",
        service_description="desc",
        service_framework="crewai",
        service_tools=[],
        service_url="http://localhost",
        service_team="team",
        region="r",
        environment="dev",
    )

    def test_basic_metadata(self):
        request = RequestView(
            smtip_tid="tid",
            user_id="u",
            smtip_feature="f",
            model="m",
            reasoning_effort=None,
            correlation_id="",
            session_id="s",
            conversation_id=None,
            agent_name=None,
        )
        meta = _build_metadata(
            request, session_id="s", trace_name="trace-1", svc=self._SVC
        )
        assert meta["trace_name"] == "trace-1"
        assert "all_tags" in meta

    def test_metadata_includes_root_span_name(self):
        from api.observability.pipeline import _ROOT_SPAN_NAME

        request = RequestView(
            smtip_tid="tid",
            user_id="u",
            smtip_feature="f",
            model="m",
            reasoning_effort=None,
            correlation_id="",
            session_id="s",
            conversation_id=None,
            agent_name=None,
        )
        meta = _build_metadata(
            request, session_id="s", trace_name="trace-1", svc=self._SVC
        )
        assert meta["root_span_name"] == _ROOT_SPAN_NAME
        assert meta["root_span_name"] == "AgentRequest"


# ---------------------------------------------------------------------------
# create_pipeline_dependencies
# ---------------------------------------------------------------------------


class TestCreatePipelineDependencies:
    _SVC = ServiceConfig(
        application_name="test",
        trace_type="app",
        service_id="svc-1",
        service_name="test-svc",
        service_description="desc",
        service_framework="crewai",
        service_tools=[],
        service_url="http://localhost",
        service_team="ai",
        region="us",
        environment="dev",
    )

    def test_returns_three_callables(self):
        with (
            patch("api.observability.pipeline.trace_llm"),
            patch("api.observability.pipeline.trace_external_call"),
        ):
            ctx_fn, ai_fn, prompt_fn = create_pipeline_dependencies(
                application_name="test",
                common_service_kwargs=self._SVC,
                agent_runtime_config={},
                agent_prompt_config={},
                agents_config_path=Path("/tmp/agents.yaml"),
                tasks_config_path=Path("/tmp/tasks.yaml"),
                prompt_config_path=Path("/tmp/prompt.yaml"),
            )
        assert callable(ctx_fn)
        assert callable(ai_fn)
        assert callable(prompt_fn)


# ---------------------------------------------------------------------------
# Pipeline context integration (through TestClient)
# ---------------------------------------------------------------------------


class TestPipelineContextIntegration:
    _SVC_KWARGS = ServiceConfig(
        application_name="test-app",
        trace_type="app",
        service_id="svc-1",
        service_name="test-svc",
        service_description="desc",
        service_framework="crewai",
        service_tools=[],
        service_url="http://localhost",
        service_team="ai",
        region="us",
        environment="dev",
    )

    def setup_method(self):
        self._mock_root_obs = MagicMock()
        mock_trace_cm = MagicMock()
        mock_trace_cm.__enter__ = MagicMock(return_value=self._mock_root_obs)
        mock_trace_cm.__exit__ = MagicMock(return_value=False)

        self._mock_ext_obs = MagicMock()
        mock_ext_cm = MagicMock()
        mock_ext_cm.__enter__ = MagicMock(return_value=self._mock_ext_obs)
        mock_ext_cm.__exit__ = MagicMock(return_value=False)

        self._patcher_trace = patch(
            "api.observability.pipeline.trace_llm",
            return_value=mock_trace_cm,
        )
        self._patcher_ext = patch(
            "api.observability.pipeline.trace_external_call",
            return_value=mock_ext_cm,
        )
        self._patcher_trace.start()
        self._patcher_ext.start()

    def teardown_method(self):
        self._patcher_ext.stop()
        self._patcher_trace.stop()

    def _make_deps(self):
        ctx_fn, ai_fn, prompt_fn = create_pipeline_dependencies(
            application_name="test-app",
            common_service_kwargs=self._SVC_KWARGS,
            agent_runtime_config={},
            agent_prompt_config={},
            agents_config_path=Path("/tmp/agents.yaml"),
            tasks_config_path=Path("/tmp/tasks.yaml"),
            prompt_config_path=Path("/tmp/prompt.yaml"),
        )
        return ctx_fn, ai_fn, prompt_fn, self._mock_root_obs, self._mock_ext_obs

    def _make_app(self):
        ctx_fn, _, _, _, _ = self._make_deps()
        app = FastAPI()
        from fastapi import Depends

        @app.post("/test")
        async def test_route(ctx: PipelineContext = Depends(ctx_fn)):
            return {"tid": ctx.smtip_tid}

        return app

    def test_missing_headers_returns_422(self):
        app = self._make_app()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/test", json={})
        assert resp.status_code == 422

    def test_successful_pipeline(self):
        ctx_fn, _, _, mock_root_obs, _ = self._make_deps()
        app = FastAPI()
        from fastapi import Depends

        @app.post("/test")
        async def test_route(ctx: PipelineContext = Depends(ctx_fn)):
            ctx.handler_output = "done"
            return {"tid": ctx.smtip_tid}

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/test",
            json={"model": "gpt-4o", "tags": {"env": "test"}},
            headers={
                "x-smtip-tid": "t1",
                "x-smtip-feature": "f1",
                "x-smtip-uid": "u1",
                "x-smtip-cid": "c1",
                "x-smtip-sid": "s1",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["tid"] == "t1"

    def test_pipeline_calls_set_business_context(self):
        ctx_fn, _, _, _, _ = self._make_deps()
        app = FastAPI()
        from fastapi import Depends

        @app.post("/test")
        async def test_route(ctx: PipelineContext = Depends(ctx_fn)):
            return {"ok": True}

        with patch("api.observability.pipeline.set_business_context") as mock_set_biz:
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post(
                "/test",
                json={
                    "model": "gpt-4o",
                    "conversation_id": "conv-1",
                    "agent_name": "my_agent",
                },
                headers={
                    "x-smtip-tid": "t1",
                    "x-smtip-feature": "f1",
                    "x-smtip-uid": "u1",
                    "x-smtip-sid": "s1",
                },
            )
        assert resp.status_code == 200
        mock_set_biz.assert_called_once()
        call_kwargs = mock_set_biz.call_args
        assert call_kwargs.kwargs["tenant_id"] == "t1"
        assert call_kwargs.kwargs["user_id"] == "u1"
        assert call_kwargs.kwargs["feature"] == "f1"
        assert call_kwargs.kwargs["session_id"] == "s1"
        assert call_kwargs.kwargs["conversation_id"] == "conv-1"
        assert call_kwargs.kwargs["agent_name"] == "my_agent"

    def test_pipeline_uses_get_current_trace_id(self):
        ctx_fn, _, _, _, _ = self._make_deps()
        app = FastAPI()
        from fastapi import Depends

        captured_trace_id = {}

        @app.post("/test")
        async def test_route(ctx: PipelineContext = Depends(ctx_fn)):
            captured_trace_id["value"] = ctx.trace_id
            return {"ok": True}

        with patch(
            "api.observability.pipeline.get_current_trace_id",
            return_value="otel-trace-abc123",
        ):
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post(
                "/test",
                json={},
                headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
            )
        assert resp.status_code == 200
        assert captured_trace_id["value"] == "otel-trace-abc123"

    def test_pipeline_generates_fallback_trace_id_when_otel_empty(self):
        ctx_fn, _, _, _, _ = self._make_deps()
        app = FastAPI()
        from fastapi import Depends

        captured_trace_id = {}

        @app.post("/test")
        async def test_route(ctx: PipelineContext = Depends(ctx_fn)):
            captured_trace_id["value"] = ctx.trace_id
            return {"ok": True}

        with patch(
            "api.observability.pipeline.get_current_trace_id",
            return_value="",
        ):
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post(
                "/test",
                json={},
                headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
            )
        assert resp.status_code == 200
        # Should be a 32-char hex string (secrets.token_hex(16))
        assert len(captured_trace_id["value"]) == 32
        int(captured_trace_id["value"], 16)  # must be valid hex

    def test_empty_tid_returns_error(self):
        ctx_fn, _, _, _, _ = self._make_deps()
        app = FastAPI()
        from fastapi import Depends

        from api.exceptions import register_exception_handlers

        @app.post("/test")
        async def test_route(ctx: PipelineContext = Depends(ctx_fn)):
            return {"tid": ctx.smtip_tid}

        register_exception_handlers(app)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/test",
            json={},
            headers={"x-smtip-tid": " ", "x-smtip-feature": "f1"},
        )
        assert resp.status_code == 400

    def test_app_exception_in_handler(self):
        from api.exceptions import AppException, register_exception_handlers

        ctx_fn, _, _, _, _ = self._make_deps()
        app = FastAPI()
        from fastapi import Depends

        @app.post("/test")
        async def test_route(ctx: PipelineContext = Depends(ctx_fn)):
            raise AppException("test error")

        register_exception_handlers(app)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/test",
            json={},
            headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
        )
        assert resp.status_code == 500

    def test_generic_exception_in_handler(self):
        from api.exceptions import register_exception_handlers

        ctx_fn, _, _, _, _ = self._make_deps()
        app = FastAPI()
        from fastapi import Depends

        @app.post("/test")
        async def test_route(ctx: PipelineContext = Depends(ctx_fn)):
            raise RuntimeError("boom")

        register_exception_handlers(app)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/test",
            json={},
            headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
        )
        assert resp.status_code == 500


class TestRequireAiConfig:
    _SVC_KWARGS = TestPipelineContextIntegration._SVC_KWARGS

    def test_successful_config_fetch(self):
        from api.exceptions import register_exception_handlers

        mock_root_obs = MagicMock()
        mock_trace_cm = MagicMock()
        mock_trace_cm.__enter__ = MagicMock(return_value=mock_root_obs)
        mock_trace_cm.__exit__ = MagicMock(return_value=False)

        mock_ext_obs = MagicMock()
        mock_ext_cm = MagicMock()
        mock_ext_cm.__enter__ = MagicMock(return_value=mock_ext_obs)
        mock_ext_cm.__exit__ = MagicMock(return_value=False)

        with (
            patch("api.observability.pipeline.trace_llm", return_value=mock_trace_cm),
            patch(
                "api.observability.pipeline.trace_external_call",
                return_value=mock_ext_cm,
            ) as mock_trace_ext,
            patch(
                "api.observability.pipeline.get_agent_configs",
                new_callable=AsyncMock,
                return_value={"enabled": True},
            ),
        ):
            ctx_fn, ai_fn, _ = create_pipeline_dependencies(
                application_name="test-app",
                common_service_kwargs=self._SVC_KWARGS,
                agent_runtime_config={},
                agent_prompt_config={},
                agents_config_path=Path("/tmp/a.yaml"),
                tasks_config_path=Path("/tmp/t.yaml"),
                prompt_config_path=Path("/tmp/p.yaml"),
            )

            app = FastAPI()
            from fastapi import Depends

            @app.post("/test")
            async def route(
                ctx: PipelineContext = Depends(ctx_fn),
                _: None = Depends(ai_fn),
            ):
                return {"ok": True}

            register_exception_handlers(app)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post(
                "/test",
                json={},
                headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
            )
            assert resp.status_code == 200
            # Verify config fetch uses the standardized span name constant
            mock_trace_ext.assert_called()
            call_kwargs = mock_trace_ext.call_args
            assert call_kwargs.kwargs["name"] == "AgentConfigFetch"

    def test_config_not_found_raises_403(self):
        from api.exceptions import register_exception_handlers

        mock_root_obs = MagicMock()
        mock_trace_cm = MagicMock()
        mock_trace_cm.__enter__ = MagicMock(return_value=mock_root_obs)
        mock_trace_cm.__exit__ = MagicMock(return_value=False)

        mock_ext_obs = MagicMock()
        mock_ext_cm = MagicMock()
        mock_ext_cm.__enter__ = MagicMock(return_value=mock_ext_obs)
        mock_ext_cm.__exit__ = MagicMock(return_value=False)

        with (
            patch("api.observability.pipeline.trace_llm", return_value=mock_trace_cm),
            patch(
                "api.observability.pipeline.trace_external_call",
                return_value=mock_ext_cm,
            ),
            patch(
                "api.observability.pipeline.get_agent_configs",
                new_callable=AsyncMock,
                return_value=None,
            ),
        ):
            ctx_fn, ai_fn, _ = create_pipeline_dependencies(
                application_name="test-app",
                common_service_kwargs=self._SVC_KWARGS,
                agent_runtime_config={},
                agent_prompt_config={},
                agents_config_path=Path("/tmp/a.yaml"),
                tasks_config_path=Path("/tmp/t.yaml"),
                prompt_config_path=Path("/tmp/p.yaml"),
            )

            app = FastAPI()
            from fastapi import Depends

            @app.post("/test")
            async def route(
                ctx: PipelineContext = Depends(ctx_fn),
                _: None = Depends(ai_fn),
            ):
                return {"ok": True}

            register_exception_handlers(app)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post(
                "/test",
                json={},
                headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
            )
            assert resp.status_code == 403

    def test_tenant_unavailable_raises_503(self):
        from api.exceptions import register_exception_handlers
        from api.tenant import TenantConfigUnavailableError

        mock_root_obs = MagicMock()
        mock_trace_cm = MagicMock()
        mock_trace_cm.__enter__ = MagicMock(return_value=mock_root_obs)
        mock_trace_cm.__exit__ = MagicMock(return_value=False)

        mock_ext_obs = MagicMock()
        mock_ext_cm = MagicMock()
        mock_ext_cm.__enter__ = MagicMock(return_value=mock_ext_obs)
        mock_ext_cm.__exit__ = MagicMock(return_value=False)

        with (
            patch("api.observability.pipeline.trace_llm", return_value=mock_trace_cm),
            patch(
                "api.observability.pipeline.trace_external_call",
                return_value=mock_ext_cm,
            ),
            patch(
                "api.observability.pipeline.get_agent_configs",
                new_callable=AsyncMock,
                side_effect=TenantConfigUnavailableError("unavailable"),
            ),
        ):
            ctx_fn, ai_fn, _ = create_pipeline_dependencies(
                application_name="test-app",
                common_service_kwargs=self._SVC_KWARGS,
                agent_runtime_config={},
                agent_prompt_config={},
                agents_config_path=Path("/tmp/a.yaml"),
                tasks_config_path=Path("/tmp/t.yaml"),
                prompt_config_path=Path("/tmp/p.yaml"),
            )

            app = FastAPI()
            from fastapi import Depends

            @app.post("/test")
            async def route(
                ctx: PipelineContext = Depends(ctx_fn),
                _: None = Depends(ai_fn),
            ):
                return {"ok": True}

            register_exception_handlers(app)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post(
                "/test",
                json={},
                headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
            )
            assert resp.status_code == 503


class TestRequirePromptSync:
    _SVC_KWARGS = TestPipelineContextIntegration._SVC_KWARGS

    def test_prompt_sync_local(self, tmp_path):
        from api.exceptions import register_exception_handlers

        mock_root_obs = MagicMock()
        mock_trace_cm = MagicMock()
        mock_trace_cm.__enter__ = MagicMock(return_value=mock_root_obs)
        mock_trace_cm.__exit__ = MagicMock(return_value=False)

        mock_ext_obs = MagicMock()
        mock_ext_cm = MagicMock()
        mock_ext_cm.__enter__ = MagicMock(return_value=mock_ext_obs)
        mock_ext_cm.__exit__ = MagicMock(return_value=False)

        agents_path = tmp_path / "agents.yaml"
        agents_path.write_text("agent: test")
        tasks_path = tmp_path / "tasks.yaml"
        tasks_path.write_text("task: test")

        agent_prompt_config = {
            "Agents": [
                {"agent1": {"name": "a1", "Labels": [], "Version": [], "Tags": []}}
            ],
            "Tasks": [
                {"task1": {"name": "t1", "Labels": [], "Version": [], "Tags": []}}
            ],
        }

        with (
            patch("api.observability.pipeline.trace_llm", return_value=mock_trace_cm),
            patch(
                "api.observability.pipeline.trace_external_call",
                return_value=mock_ext_cm,
            ),
            patch(
                "api.observability.pipeline.get_agent_configs",
                new_callable=AsyncMock,
                return_value={"ok": True},
            ),
        ):
            ctx_fn, _, prompt_fn = create_pipeline_dependencies(
                application_name="test-app",
                common_service_kwargs=self._SVC_KWARGS,
                agent_runtime_config={},
                agent_prompt_config=agent_prompt_config,
                agents_config_path=agents_path,
                tasks_config_path=tasks_path,
                prompt_config_path=tmp_path / "prompt.yaml",
            )

            app = FastAPI()
            from fastapi import Depends

            @app.post("/test")
            async def route(
                ctx: PipelineContext = Depends(ctx_fn),
                _: None = Depends(prompt_fn),
            ):
                return {"ok": True}

            register_exception_handlers(app)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post(
                "/test",
                json={},
                headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
            )
            assert resp.status_code == 200

    def test_prompt_sync_with_langfuse(self, tmp_path):
        from api.exceptions import register_exception_handlers

        mock_root_obs = MagicMock()
        mock_trace_cm = MagicMock()
        mock_trace_cm.__enter__ = MagicMock(return_value=mock_root_obs)
        mock_trace_cm.__exit__ = MagicMock(return_value=False)

        mock_ext_obs = MagicMock()
        mock_ext_cm = MagicMock()
        mock_ext_cm.__enter__ = MagicMock(return_value=mock_ext_obs)
        mock_ext_cm.__exit__ = MagicMock(return_value=False)

        agents_path = tmp_path / "agents.yaml"
        agents_path.write_text("agent: test")
        tasks_path = tmp_path / "tasks.yaml"
        tasks_path.write_text("task: test")

        with (
            patch("api.observability.pipeline.trace_llm", return_value=mock_trace_cm),
            patch(
                "api.observability.pipeline.trace_external_call",
                return_value=mock_ext_cm,
            ),
            patch(
                "api.observability.pipeline.get_agent_configs",
                new_callable=AsyncMock,
                return_value={"ok": True},
            ),
            patch(
                "api.observability.pipeline.sync_prompts_to_files_in_crewai",
            ) as mock_sync,
        ):
            ctx_fn, _, prompt_fn = create_pipeline_dependencies(
                application_name="test-app",
                common_service_kwargs=self._SVC_KWARGS,
                agent_runtime_config={"prompt_management": {"enabled": True}},
                agent_prompt_config={},
                agents_config_path=agents_path,
                tasks_config_path=tasks_path,
                prompt_config_path=tmp_path / "prompt.yaml",
            )

            app = FastAPI()
            from fastapi import Depends

            @app.post("/test")
            async def route(
                ctx: PipelineContext = Depends(ctx_fn),
                _: None = Depends(prompt_fn),
            ):
                return {"ok": True}

            register_exception_handlers(app)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post(
                "/test",
                json={},
                headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
            )
            assert resp.status_code == 200
            mock_sync.assert_called_once()

    def test_prompt_sync_failure_does_not_crash(self, tmp_path):
        from api.exceptions import register_exception_handlers

        mock_root_obs = MagicMock()
        mock_trace_cm = MagicMock()
        mock_trace_cm.__enter__ = MagicMock(return_value=mock_root_obs)
        mock_trace_cm.__exit__ = MagicMock(return_value=False)

        mock_ext_obs = MagicMock()
        mock_ext_cm = MagicMock()
        mock_ext_cm.__enter__ = MagicMock(return_value=mock_ext_obs)
        mock_ext_cm.__exit__ = MagicMock(return_value=False)

        with (
            patch("api.observability.pipeline.trace_llm", return_value=mock_trace_cm),
            patch(
                "api.observability.pipeline.trace_external_call",
                return_value=mock_ext_cm,
            ),
            patch(
                "api.observability.pipeline.get_agent_configs",
                new_callable=AsyncMock,
                return_value={"ok": True},
            ),
            patch(
                "api.observability.pipeline.sync_prompts_to_files_in_crewai",
                side_effect=RuntimeError("sync failed"),
            ),
        ):
            ctx_fn, _, prompt_fn = create_pipeline_dependencies(
                application_name="test-app",
                common_service_kwargs=self._SVC_KWARGS,
                agent_runtime_config={"prompt_management": {"enabled": True}},
                agent_prompt_config={},
                agents_config_path=tmp_path / "agents.yaml",
                tasks_config_path=tmp_path / "tasks.yaml",
                prompt_config_path=tmp_path / "prompt.yaml",
            )

            app = FastAPI()
            from fastapi import Depends

            @app.post("/test")
            async def route(
                ctx: PipelineContext = Depends(ctx_fn),
                _: None = Depends(prompt_fn),
            ):
                return {"ok": True}

            register_exception_handlers(app)
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post(
                "/test",
                json={},
                headers={"x-smtip-tid": "t1", "x-smtip-feature": "f1"},
            )
            assert resp.status_code == 200


# ---------------------------------------------------------------------------
# trace_ws_lifecycle decorator
# ---------------------------------------------------------------------------


class TestTraceWsLifecycle:
    def test_decorator_wraps_function(self):
        @trace_ws_lifecycle(key="val")
        async def handler(request):
            return "ok"

        assert handler.__name__ == "handler"

    @pytest.mark.asyncio
    async def test_invalid_json_closes_socket(self):
        @trace_ws_lifecycle()
        async def handler(request):
            return {"result": "ok"}

        ws = AsyncMock()
        ws.receive_text = AsyncMock(return_value="not json{{{")
        await handler(ws)
        ws.accept.assert_awaited_once()
        ws.send_json.assert_any_await({"type": "connected"})
        ws.close.assert_awaited()

    @pytest.mark.asyncio
    async def test_successful_execution(self):
        @trace_ws_lifecycle(agent="test")
        async def handler(request):
            return SimpleNamespace(
                pydantic=SimpleNamespace(model_dump=lambda: {"k": "v"})
            )

        ws = AsyncMock()
        ws.receive_text = AsyncMock(return_value='{"input": "hello"}')
        await handler(ws)
        ws.accept.assert_awaited_once()

        result_calls = [
            c
            for c in ws.send_json.await_args_list
            if isinstance(c.args[0], dict) and c.args[0].get("type") == "result"
        ]
        assert len(result_calls) == 1
        payload = result_calls[0].args[0]["payload"]
        assert payload["success"] is True
        assert payload["data"] == {"k": "v"}

    @pytest.mark.asyncio
    async def test_exception_sends_error(self):
        @trace_ws_lifecycle()
        async def handler(request):
            raise RuntimeError("crew failed")

        ws = AsyncMock()
        ws.receive_text = AsyncMock(return_value='{"input": "hi"}')
        await handler(ws)
        error_calls = [
            c
            for c in ws.send_json.await_args_list
            if isinstance(c.args[0], dict) and c.args[0].get("type") == "error"
        ]
        assert len(error_calls) >= 1
        assert "crew failed" in error_calls[-1].args[0].get("message", "")

    @pytest.mark.asyncio
    async def test_result_with_model_dump(self):
        @trace_ws_lifecycle()
        async def handler(request):
            return SimpleNamespace(model_dump=lambda: {"direct": True})

        ws = AsyncMock()
        ws.receive_text = AsyncMock(return_value="{}")
        await handler(ws)
        result_calls = [
            c
            for c in ws.send_json.await_args_list
            if isinstance(c.args[0], dict) and c.args[0].get("type") == "result"
        ]
        assert result_calls[0].args[0]["payload"]["data"] == {"direct": True}

    @pytest.mark.asyncio
    async def test_result_with_str(self):
        @trace_ws_lifecycle()
        async def handler(request):
            return "plain string result"

        ws = AsyncMock()
        ws.receive_text = AsyncMock(return_value="{}")
        await handler(ws)
        result_calls = [
            c
            for c in ws.send_json.await_args_list
            if isinstance(c.args[0], dict) and c.args[0].get("type") == "result"
        ]
        assert result_calls[0].args[0]["payload"]["data"] == "plain string result"

    @pytest.mark.asyncio
    async def test_receive_exception(self):
        @trace_ws_lifecycle()
        async def handler(request):
            return "ok"

        ws = AsyncMock()
        ws.receive_text = AsyncMock(side_effect=RuntimeError("disconnected"))
        await handler(ws)
        ws.close.assert_awaited()
