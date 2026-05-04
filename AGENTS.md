# Wf Ai Agent

This project was scaffolded from the Simpplr AI Agent Boilerplate using Copier.

This file is **Cursor Agent context** (like `CLAUDE.md` for Claude Code). It is loaded to orient the agent on architecture and conventions. For Claude Code, use `CLAUDE.md` and `.claude/commands/` instead.

## Architecture

- **Framework**: FastAPI + agent registry with auto-discovery
- **Primary framework**: OpenAI SDK
- **Agent discovery**: Agents are found by scanning `src/ai_agents/<team>/<agent>/meta.yaml` at startup. No manual registration needed.
- **Base class**: All agents subclass `RegisteredAgent[RequestT, ResponseT]` from `ai_agents.base` and override `async execute(request, context)`
- **Frameworks supported per-agent**: CrewAI, OpenAI SDK, Minimal — each agent can use a different framework
- **Config**: `master_config.yaml` at project root controls runtime toggles (databases, endpoints, memory)

## Project Structure

```
src/
  ai_agents/                    # Agent registry + discovery
    __init__.py              # AGENT_REGISTRY, auto-discovery logic
    base.py                  # AgentExecutionContext, StandardCrewMixin
    frameworks.py            # AgentFramework enum
    <team_name>/             # Team folder
      team.yaml              # Team metadata
      <agent_name>/          # One folder per agent
        meta.yaml            # Agent name, route path, description, tags (REQUIRED)
        agent.py             # RegisteredAgent subclass with execute()
        schemas.py           # Request/Response Pydantic models
        constants.py         # DEFAULT_MODEL, DEFAULT_LLM_API, DEFAULT_MAX_OUTPUT_TOKENS
        tests/               # Agent-specific tests
  api/                       # FastAPI app, routes, middleware, config
    app.py                   # FastAPI app factory, lifespan, middleware
    routes.py                # Dynamic route registration from AGENT_REGISTRY
    config.py                # Runtime config from master_config.yaml
    resources.py             # ResourceManager — connection pool lifecycle
    observability/pipeline.py # Request tracing, tenant config, prompt sync
  db_connections/            # Database connectors (lazy-loaded, vault-backed)
  utils/                     # Logging, constants, helpers
tests/                       # Project-level tests
master_config.yaml           # Runtime configuration (databases, endpoints, memory)
```

## Commands

- `make run` — Start the dev server
- `make test` — Run all tests
- `make test-unit` — Unit tests only
- `make add-agent` — Add a new agent via Copier (interactive)
- `/add-agent` — Run the Cursor project command (`.cursor/commands/add-agent.md`) to create or implement an agent from natural language (recommended in Cursor)

## Conventions

- Agent names: `snake_case` (e.g. `content_summariser`)
- Class names: `PascalCase` + `Agent` suffix (e.g. `ContentSummariserAgent`)
- Route paths: `/kebab-case` (e.g. `/content-summariser`)
- Team folders group related agents; each team has a `team.yaml`
- Tests live inside each agent folder at `tests/`
- Requests inherit from `pydantic.BaseModel`; responses use `AgentResponse[PayloadT]` from `simpplr_agent_runtime`
