# Prj AI Doc Extract

Prj AI Doc Extract: generated from the skeletons catalog

Generated from the `ai-doc-extract` template (A6) of the skeletons catalog: the catalog's `py-django` service (Job/JobItem,
Celery) plus an **extraction** app: documents in, validated invoices out, uncertain ones to a person.

> Generated in the catalog's generation pass (2026-11-28) and **not yet verified** by the catalog harness.

## Extraction

```bash
curl -F files=@invoice.pdf localhost:12500/api/v1/extraction/uploads      # 202 + job id
curl localhost:12500/api/v1/extraction/uploads/<upload id>                # status, data, issues
```

1. **Upload** → one `extract.documents` job, one item per document (retries, progress and cancellation from
   Job/JobItem).
2. **Extract** (`extraction/extractor.py`): the PDF as a document block, the versioned prompt
   `extraction/prompts/extract.v1.md`, structured output into the Pydantic `Invoice` (`messages.parse`), refusals
   handled (`stop_reason`), cost logged per call.
3. **Decide** (`extraction/rules.py`, pure): lines must add up to the total, no future dates, confidence ≥
   `REVIEW_MIN_CONFIDENCE`; otherwise the extraction waits in the **review queue** (Django admin → Extractions,
   filter `needs_review`, approve / reject actions).
4. **Bulk** (`extraction/batches.py`): Message Batches with the same request and a JSON schema output, half price,
   results keyed by `custom_id`; collect when the batch has ended.

The model is configuration (`LLM_*` per stage): recorded responses in `local`/`ci`
(`tests/cassettes/extract.json`, served by a replay transport under the real SDK), the real model in `stg`/`prod`.

## Quick start

```bash
make setup     # uv sync (creates uv.lock: commit it) + git hooks
make up        # web + worker + beat + Redis + Postgres + migrations on http://127.0.0.1:12500
make ci        # what the PR pipeline runs (incl. Testcontainers and a Docker smoke test)
make down
```
For a reload loop on the host: `make up` (for the database and Redis), then `make run` and `make worker`.
Admin user: `uv run python -m prj_ai_doc_extract.manage createsuperuser`, then `/admin/`.

## Run with a local model (no key, no spend)

`LLM_PROVIDER=local` (D-90 in the catalog) points the same Anthropic SDK at a model server on this machine:
[Ollama](https://ollama.com) 0.14 or later (its Anthropic-compatible `/v1/messages`), or llama.cpp `llama-server` /
LM Studio. Nothing leaves the machine.

```bash
ollama pull qwen3:8b                 # ~5 GB; fits a 16 GB WSL2 share on CPU
make test-local-llm                  # opt-in tests: one real request per model path (skipped if no server)
LLM_PROVIDER=local LLM_MODE=live make run        # the service on the local model
```

| Setting | Default | Notes |
|---|---|---|
| `LLM_LOCAL_BASE_URL` | `http://127.0.0.1:11434` | must be local (loopback, private IP, `host.docker.internal`): anything else is refused |
| `LLM_LOCAL_MODEL` | `qwen3:8b` | any model the server has; pick one with tool support for tools |
| `LLM_LOCAL_MAX_TOKENS` | `2048` | a hard cap: a laptop CPU writes a few tokens per second |
| `LLM_LOCAL_THINK` | `false` | thinking models otherwise write hundreds of hidden tokens first |
| `LLM_LOCAL_JSON` | `ollama` | structured output via Ollama's `format: <schema>`; `prompt` for other servers |
| `LLM_LOCAL_TIMEOUT_S` | `300` | per request |

What changes locally (`capabilities()` in `llm/client.py` decides, never the provider name):
- **Extraction:** no PDF document blocks and no structured output: the PDF text is extracted with pypdf and the
  invoice comes back through `local_structured` (schema-constrained, validated, one retry).
- **Batches:** none locally; `batches.submit` refuses. Start a job instead (one item per upload).
- **Stages:** `ci` keeps replaying recorded Claude responses; `stg`/`prod` refuse `local` (no local server there).
- **From a container:** set the base URL to `http://host.docker.internal:11434`. **WSL2 with Ollama on Windows:**
  `networkingMode=mirrored` in `.wslconfig` makes `127.0.0.1` work.
- Token counts from a local server are approximations; cost is logged as 0.


## Endpoints

| Path | What |
|---|---|
| `GET /healthz` | liveness (no dependencies), with the build version |
| `GET /readyz` | readiness: the database and the broker answer (503 otherwise) |
| `/api/v1/notes` | the example API: create, list (paging, `include_archived`), get, update, archive |
| `/api/v1/jobs` | jobs: create (`Idempotency-Key`), list, get (counts + progress %), items (filter by status), cancel, retry |
| `GET /` | a small HTML page (forms, no JavaScript): the target of the test-automation templates |
| `/admin/` | Django admin: notes; jobs with progress, items inline, cancel / retry actions |
| `/api/v1/openapi.json`, `/api/v1/docs` | only when `DOCS_ENABLED=true` (local, ci, stg) |

Errors are RFC 9457 problem details (`application/problem+json`).

## Jobs: one action, many units of work

A **job** has a `kind`, `params` and one **item** per unit of work; the kind's handler is registered by a feature
(`jobs.registry`): `plan(params) -> payloads` once at creation, `handle(payload) -> result` per item. The example
kind `notes.archive_old` (`{"days": 30}`) archives every note not updated for that many days, one item per note.

```bash
curl -X POST localhost:12500/api/v1/jobs -H 'Content-Type: application/json' -H 'Idempotency-Key: k1' \
     -d '{"kind": "notes.archive_old", "params": {"days": 30}}'
```

- **Statuses**: job `pending → running → succeeded | failed | partially_failed | cancelled`; items `pending →
  running → succeeded | failed | cancelled` (a failed job's items can be retried).
- **Retries**: `RetryableError` (or any unexpected exception) retries with exponential backoff and full jitter up to
  the kind's `max_attempts`; `PermanentError` fails the item at once.
- **Exactly-once finish**: an item is claimed with `SELECT … FOR UPDATE SKIP LOCKED` and leased to one worker
  (`JOB_LEASE_SECONDS`); its outcome and the job's counters are written in one transaction that locks the job row,
  so the final status is set exactly once (no chords). A worker that dies loses its lease and the item runs again:
  **handlers must be idempotent**.
- **Cancel**: pending items are cancelled at once; running items finish and still count.
- **Executor** (`JOB_EXECUTOR`): `celery` here: one task per item (`acks_late`, retries as delayed messages);
  beat re-sends items whose message may be lost (`jobs.requeue_stale`, every minute). The other choice of the
  template is `db`, a worker polling Postgres (`manage.py run_job_worker`). Tests use `inline`.

## Commands

| Target | Does |
|---|---|
| `make lint` / `make typecheck` | ruff, import-linter (layers), deptry / mypy strict (django-stubs) + basedpyright |
| `make test` | unit + architecture tests with branch coverage (≥ 85 %), on SQLite with the inline executor |
| `make test-int` | Testcontainers Postgres + Redis: migrations, two workers never run one item, an expired lease is taken over, cancellation, a real Celery worker |
| `make config-check` | `config/{local,ci,stg,prod}.env`: parity, no secret literals, prod invariants; loads each one |
| `make docker-build` / `make smoke` | build the image / run the stack (ephemeral ports): `/readyz`, the page, a job to `succeeded` |
| `make migrate` / `make makemigrations` | apply / create migrations |
| `make ci` | setup, lint, typecheck, test, test-int, config-check, docker-build, smoke |

## Environments: local + CI / STG / PROD

`APP_ENV` selects `config/<env>.env` (typed settings, `config/app.py`) and the Django settings module
`prj_ai_doc_extract.settings.<env>`: `base.py` holds everything, `local`/`ci`/`stg`/`prod` change only what differs
(HTTPS redirect, secure cookies, HSTS: 1 hour in ci, 1 day in stg, 1 year + preload in prod). Deployed
environments must have https URLs, no `*` host, JSON logs, no debug; prod has the API docs off. `SECRET_KEY`,
`DB_PASSWORD` and `REDIS_PASSWORD` are secrets: in `ci`/`stg`/`prod` the
file holds a `secretsmanager:` reference and the platform injects the real value as an environment variable; the
app refuses to start without it. Locally, Postgres runs with trust authentication, bound to 127.0.0.1.

## Runtime conventions

JSON logs (`env`, `service`, `version` on every line, one line per request), a non-root container with a read-only
root file system and a `HEALTHCHECK`; static files are collected at build time and served by whitenoise. The same
image runs `web` (uvicorn, ASGI), `worker`, `beat` and `migrate` (see
`compose.yaml`).

## Layout and layers

```
src/prj_ai_doc_extract/
  config/     typed settings (app.py), logging, APP_ENV -> settings module
  settings/   Django settings: base + local, ci, stg, prod (+ test)
  core/       health, the Ninja API object + problem details, access log
  notes/      the example feature: domain (pure) < models < services < jobs (the example kind) < api, views, admin
  jobs/       domain (pure) < models, ports, registry < services < executors, tasks < api, admin, worker command
  urls.py, asgi.py, manage.py, celery.py
```
`make lint` enforces the arrows (import-linter): domains are framework-free, services never import an executor,
and `jobs` knows no feature.## Delete the example

The example feature is the `notes` app (with its migration, template and tests) and its job kind
(`notes/jobs.py`). Keep `jobs/` and register your own kinds from your app's `AppConfig.ready()`.
