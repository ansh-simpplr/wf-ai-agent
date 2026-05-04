# Wf Ai Agent

Wf Ai Agent powered by AI Platform

## Quick Start

```bash
# Install dependencies
uv sync --extra dev

# Configure environment
cp .env.example .env
# Edit .env with your vault paths and credentials

# Configure AWS
aws sso login --profile aws_dev

# Add your first agent module
uvx create-simpplr-agent add-agent my_agent --team workflow_builder --framework OpenAI SDK

# Start the development server
make run
```

## API Documentation

Once running, access the API docs at:
- **Swagger:** http://localhost:8000/v1/wf-ai-agent/docs
- **ReDoc:** http://localhost:8000/v1/wf-ai-agent/redoc

## Health Check

```bash
curl http://localhost:8000/health
```

## Sample Request

A ready-to-run script is included. Start the server, then:

```bash
./sample_curl.sh
```

The script reads `SMTIP_TID` and `SMTIP_FEATURE` from your `.env` file automatically.

## Adding Agents

Each agent module is self-contained with its own framework, schemas, tests, and config. Add agents using the CLI:

```bash
# CrewAI agent
uvx create-simpplr-agent add-agent chat_summariser --team content --framework OpenAI SDK

# OpenAI SDK agent
uvx create-simpplr-agent add-agent title_generator --team newsletter --framework "OpenAI SDK"

# Minimal agent (custom logic)
uvx create-simpplr-agent add-agent health_check --team platform --framework Minimal

# Or interactively
make add-agent
```

Agents are **auto-discovered** at startup — no need to edit routes or config files.

### IDE-assisted add / implement (Claude Code and Cursor)

| IDE | Project context | Slash command |
| --- | --- | --- |
| Claude Code | `CLAUDE.md` | `/add-agent` (`.claude/commands/add-agent.md`) |
| Cursor | `AGENTS.md` | `/add-agent` (`.cursor/commands/add-agent.md`) |

Use `/add-agent` with a short description of what the agent should do. The assistant chooses **CREATE** (new folder) or **IMPLEMENT** (existing stub) and updates schemas, `agent.py`, CrewAI YAML when applicable, tests, and `sample_curl.sh` as documented in the command file.

## Project Structure

```
wf-ai-agent/
├── src/
│   ├── ai_agents/                    # Agent registry + modules
│   │   ├── __init__.py            # Auto-discovery, AGENT_REGISTRY
│   │   ├── base.py                # AgentExecutionContext
│   │   └── <team>/               # Team folders (created by add-agent)
│   │       ├── team.yaml
│   │       └── <agent>/          # Agent module
│   │           ├── meta.yaml      # Route path, description, tags
│   │           ├── agent.py       # RegisteredAgent subclass
│   │           ├── schemas.py     # Request/response models
│   │           ├── constants.py   # LLM defaults
│   │           ├── crew.py        # (CrewAI) Crew definition
│   │           ├── config/        # (CrewAI) Agent/task YAML prompts
│   │           ├── tools/         # (CrewAI) Custom tools
│   │           └── tests/         # Co-located tests
│   ├── api/                       # FastAPI layer (framework-agnostic)
│   │   ├── __init__.py            # App factory, lifespan, middleware
│   │   ├── routes.py              # Route factory + auto-registration
│   │   ├── agent_service.py       # Retry logic, crew/SDK execution
│   │   ├── schemas.py             # Health, Probe, Error, Metrics
│   │   ├── exceptions.py          # AppException hierarchy
│   │   ├── tenant.py              # Tenant validation
│   │   └── observability/         # Pipeline DI, trace utilities
│   ├── utils/                     # Logging, Langfuse retry
│   └── db_connections/            # Database connectors (Vault-backed)
├── tests/                         # Infrastructure tests
├── helm-values/                   # Kubernetes deployment configs
├── master_config.yaml             # Agent registry + runtime config
├── pyproject.toml                 # Dependencies
├── Dockerfile                     # Container build
└── Makefile                       # Development commands
```

## Development

```bash
# Run all tests (infra + co-located agent tests)
make test

# Run tests with coverage
make test-cov

# Run linters and formatters
make check

# Setup git hooks (run once)
make setup-hooks
```

## Agent Architecture


Your scaffolded agent uses the **OpenAI SDK** with structured output via `responses.parse()`. The key files to modify:

| File | What to change |
|------|---------------|
| `schemas.py` | Add fields to `WorkflowBuilderAgentRequest` (input) and `WorkflowBuilderAgentPayload` (structured output) |
| `agent.py` | Customise the `execute()` method — build messages, set `text_format`, handle the parsed response |
| `constants.py` | Change `DEFAULT_MODEL`, `DEFAULT_LLM_API` |

**`agent.py`** — calls the LLM gateway with structured output:

```python
class WorkflowBuilderAgentAgent(RegisteredAgent[WorkflowBuilderAgentRequest, WorkflowBuilderAgentResponse]):
    async def execute(self, request, context) -> WorkflowBuilderAgentResponse:
        client = self.get_openai_client(context)
        response = await client.responses.parse(
            model=context.model or "auto-route",
            text_format=WorkflowBuilderAgentPayload,
            input=request.input_data,
        )
        parsed = response.output_parsed
        return WorkflowBuilderAgentResponse(server_request_id=context.server_request_id, data=parsed, ...)
```

**`schemas.py`** — define your input/output shape:

```python
class WorkflowBuilderAgentRequest(BaseModel):
    input_data: str = Field(..., description="Input data for the agent")

class WorkflowBuilderAgentPayload(BaseModel):
    """Structured output — add your fields here."""
    result: str = Field(..., description="Agent result")

WorkflowBuilderAgentResponse = AgentResponse[WorkflowBuilderAgentPayload]
```


The route is auto-registered from `meta.yaml` — no manual wiring needed:

```yaml
agent_name: workflow_builder_agent
path: /workflow-builder-agent
description: Workflow Builder Agent
tags: [workflow_builder_agent, workflow_builder]
```

## Key Features

- **Auto-discovery** — agents registered from filesystem, zero boilerplate
- **Pipeline DI** — composable Langfuse tracing, AI config, prompt sync
- **LLM retry** — tenacity-based with gateway error detection
- **Langfuse fallback** — graceful degradation to non-traced execution
- **Concurrent tracking** — `/metrics` endpoint with request counters
- **RFC 7807 errors** — structured error responses
- **Multi-tenancy** — `x-smtip-tid` / `x-smtip-feature` header validation
- **Observability** — Langfuse + OpenTelemetry + structured JSON logging

## Built With

- [AI Infra Python SDK](https://github.com/Simpplr/ai-platform-infra-sdk) — Core infrastructure
- [FastAPI](https://fastapi.tiangolo.com/) — Web framework
- [uv](https://github.com/astral-sh/uv) — Package manager
