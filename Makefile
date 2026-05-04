# Makefile – common dev tasks

.PHONY: help test test-unit test-api test-cov run run-api scripts-test install hooks
.PHONY: sync check setup-hooks push clean add-agent

PORT ?= 8000
HOST ?= 0.0.0.0
AGENT_MODULE_TEMPLATE ?= agent-module

help:
	@echo "Targets:"
	@echo "  make sync          – install dependencies (including dev)"
	@echo "  make test          – run pytest (unit + API, no LLM/vault)"
	@echo "  make test-unit     – run unit tests only"
	@echo "  make test-api      – run API route tests only"
	@echo "  make test-cov      – run tests with coverage"
	@echo "  make run           – start API server (uvicorn, reload)"
	@echo "  make add-agent     – scaffold a new agent module (interactive)"
	@echo "  make hooks         – run pre-commit on all files"
	@echo "  make setup-hooks   – install pre-commit and pre-push hooks"
	@echo "  make check         – sync + run pre-commit on all files"
	@echo "  make push          – run check, then git push"
	@echo "  make clean         – remove build artifacts"
	@echo ""
	@echo "Overrides: PORT=8000 HOST=0.0.0.0 (e.g. make run PORT=5000)"

sync:
	uv sync --extra dev

test:
	uv run pytest tests/ src/ai_agents/ -v --tb=short

test-unit:
	uv run pytest tests/ src/ai_agents/ -v -m unit --tb=short

test-api:
	uv run pytest tests/ -v -m api --tb=short

test-cov: sync
	PYTHONPATH=src uv run pytest --cov --cov-report=term-missing --cov-fail-under=80

run run-api:
	uv run uvicorn api:app --reload --host $(HOST) --port $(PORT) --env-file .env

add-agent:
	@echo "Adding a new agent module..."
	@copier copy $(AGENT_MODULE_TEMPLATE) src/ai_agents/ --trust

scripts-test:
	uv run python scripts/run_all_tests.py

install:
	uv sync

hooks:
	uv run pre-commit run --all-files

setup-hooks: sync
	uv run pre-commit install
	uv run pre-commit install --hook-type pre-push
	@echo "Pre-commit and pre-push hooks installed."

check: sync
	uv run pre-commit run --all-files

push: check
	@if [ -n "$$(git status --short)" ]; then \
		echo "You have uncommitted changes."; \
		echo "Commit all and push? [y/N]"; \
		read resp; \
		case "$$resp" in y|Y) \
			git add -A && git commit -m "chore: commit before push"; \
			;; \
		*) \
			echo "Push aborted."; \
			exit 1; \
			;; \
		esac; \
	fi
	@echo "Pushing..."
	git push --no-verify $(PUSH_ARGS)

clean:
	rm -rf dist/
	rm -rf .mypy_cache/
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	rm -rf .pytest_cache/
	@echo "Cleaned dist, .mypy_cache, __pycache__, .pytest_cache"
