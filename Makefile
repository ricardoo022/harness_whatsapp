.PHONY: help dev setup db migrate api worker frontend up down reset logs lint format format-check fix typecheck check ci test test-x test-v test-live test-media test-demo test-demo-up test-flows clean

# Output colors
CYAN := \033[36m
RESET := \033[0m

##@ General
help: ## Shows this help message
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage:\n  make $(CYAN)<command>$(RESET)\n"} /^[a-zA-Z_-]+:.*?##/ { printf "  $(CYAN)%-15s$(RESET) %s\n", $$1, $$2 } /^##@/ { printf "\n%s\n", substr($$0, 5) } ' $(MAKEFILE_LIST)

##@ Setup
setup: ## Creates .venv and installs dependencies
	uv venv
	uv pip install -e ".[dev]"

##@ Development
dev: ## Starts LangGraph Studio (agent development)
	uv run langgraph dev

db: ## Starts only PostgreSQL (with pgvector)
	docker compose up -d db

migrate: ## Applies pending database migrations
	uv run python db/migrate.py

api: ## Runs the API locally (outside Docker)
	uv run uvicorn whatsapp_langchain.server.main:app --reload --port 8000

worker: ## Runs the Worker locally (outside Docker)
	uv run python -m whatsapp_langchain.worker.main

frontend: ## Runs the Admin Panel (Next.js)
	cd frontend && npm run dev

##@ Docker
up: ## Starts all services (API + Worker + Frontend + DB)
	docker compose up -d

down: ## Stops all services
	docker compose down

reset: ## Resets the Docker stack (removes containers/network/volumes and rebuilds)
	docker compose down -v --remove-orphans
	docker compose up -d --build
	docker compose ps

logs: ## Shows logs for all services
	docker compose logs -f

##@ Code Quality
# These commands check style and types, NOT logic.
# To test logic, use: make test
#
# Typical flow:
#   make fix && make format   # Fix and format
#   make check                # Verify everything is ok
#   git commit

lint: ## Finds problems (imports, syntax) — doesn't modify files
	uv run ruff check .

format: ## Formats code — MODIFIES files
	uv run ruff format .

format-check: ## Checks whether formatted — doesn't modify (for CI)
	uv run ruff format --check .

fix: ## Automatically fixes problems — MODIFIES files
	uv run ruff check --fix .

typecheck: ## Checks static types (pyright) — doesn't modify files
	uv run pyright src/

check: ## Checks everything (lint + format + types) — doesn't modify files
	uv run ruff check . && uv run ruff format --check . && uv run pyright src/

ci: ## CI/CD: checks everything + runs tests — doesn't modify files
	uv run ruff check . && uv run ruff format --check . && uv run pyright src/ && uv run pytest -m "not docker_demo"

##@ Tests
test: ## Runs all tests
	uv run pytest -m "not docker_demo"

test-x: ## Runs tests, stops at the first failure
	uv run pytest -x -m "not docker_demo"

test-v: ## Runs tests with verbose output
	uv run pytest -v -m "not docker_demo"

test-live: ## Runs live integrations against real OpenRouter (requires a valid OPENROUTER_API_KEY)
	OPENROUTER_LIVE_TESTS=1 uv run pytest tests/integration/test_context_middleware.py tests/integration/test_memory.py tests/integration/test_media_real.py -v

test-media: ## Runs real media tests (requires OPENROUTER_API_KEY)
	OPENROUTER_LIVE_TESTS=1 uv run pytest tests/integration/test_media_real.py -v -s

test-demo: ## Runs demo tests (requires the Docker stack running)
	uv run pytest -m docker_demo -v

test-demo-up: ## Brings up the Docker stack and runs demo tests
	docker compose up -d --build
	uv run pytest -m docker_demo -v

test-flows: ## Runs realistic-flow tests (requires the Docker stack)
	uv run pytest tests/integration/test_realistic_flows.py -v -s

##@ Cleanup
clean: ## Removes Python cache files
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
