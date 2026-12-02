# Prj AI Doc Extract: the skeleton contract (masterplan §4.1). `make help` lists the targets.
.DEFAULT_GOAL := help
.PHONY: test-local-llm help setup fmt lint typecheck test test-int config-check audit docs run worker beat migrate makemigrations up down docker-build smoke ci

IMAGE ?= prj-ai-doc-extract:local
VERSION ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo dev)
PORT ?= 12500

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

UV ?= uv
APP_ENV ?= local
export APP_ENV

setup: ## Install dependencies (creates uv.lock: commit it) and the git hooks
	$(UV) sync
	-$(UV) run pre-commit install --hook-type pre-commit --hook-type commit-msg

fmt: ## Format and auto-fix
	$(UV) run ruff format .
	$(UV) run ruff check --fix .

lint: ## ruff, import-linter (layers), deptry (dependencies)
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run lint-imports
	$(UV) run deptry src

typecheck: ## mypy --strict and basedpyright
	$(UV) run mypy
	$(UV) run basedpyright

test: ## Unit + architecture tests with branch coverage (fails under 85 %)
	$(UV) run pytest -m "not integration" --cov --cov-report=term --cov-report=xml

config-check: ## Validate config/{local,ci,stg,prod} (parity, secrets, invariants) and load each one
	$(UV) run python scripts/config_check.py
	@for env in local ci stg prod; do APP_ENV=$$env $(UV) run python -c "from prj_ai_doc_extract.config.app import get_settings; s = get_settings(); print('settings ok:', s.app_env)" || exit 1; done

audit: ## Known vulnerabilities in dependencies (needs network)
	$(UV) run pip-audit --progress-spinner off --skip-editable

docs: ## Build the docs (mkdocs-material + mkdocstrings)
	$(UV) run mkdocs build --strict


test-int: ## Integration tests (Testcontainers: real Postgres + Redis, concurrency and crash cases; needs Docker)
	$(UV) run pytest -m integration

run: ## Run on the host with reload (APP_ENV=local); needs `make up` for the database and Redis
	$(UV) run uvicorn prj_ai_doc_extract.asgi:application --reload --host 127.0.0.1 --port $(PORT)

worker: ## Run the job worker on the host (Celery)
	$(UV) run celery -A prj_ai_doc_extract.celery:app worker --loglevel INFO --concurrency 2

beat: ## Run Celery beat on the host (re-sends items whose message may be lost)
	$(UV) run celery -A prj_ai_doc_extract.celery:app beat --loglevel INFO --schedule .celerybeat-schedule

migrate: ## Apply database migrations for APP_ENV (default local)
	$(UV) run python -m prj_ai_doc_extract.manage migrate

makemigrations: ## Create migrations after a model change (then review and commit them)
	$(UV) run python -m prj_ai_doc_extract.manage makemigrations

up: ## Start the compose stack (web, worker, beat, Redis, Postgres, migrations) on 127.0.0.1
	VERSION=$(VERSION) docker compose up -d --build --wait

down: ## Stop the compose stack and remove its volumes
	docker compose down -v --remove-orphans

docker-build: ## Build the image ($(IMAGE), labelled with the git SHA)
	docker build --build-arg VERSION=$(VERSION) -t $(IMAGE) .

smoke: ## Start the built image (ephemeral ports, own compose project): /readyz, then a job runs to succeeded
	./scripts/smoke.sh $(IMAGE)

test-local-llm: ## (opt-in, no spend) The local_llm tests against a model server on this machine: `ollama pull qwen3:8b` first
	RUN_LOCAL_LLM=1 timeout 900 $(UV) run pytest -m local_llm tests/local_llm
ci: setup lint typecheck test test-int config-check docker-build smoke ## Everything the PR pipeline runs
