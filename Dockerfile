# syntax=docker/dockerfile:1
# Multi-stage: uv builds a virtualenv from the lock file; the runtime image has no build tools, runs as a
# non-root user, works with a read-only root file system and reports its health (masterplan §4.2).
# One image, several commands: web (default), worker, beat, migrate (see compose.yaml).
ARG PYTHON_VERSION=3.14

FROM ghcr.io/astral-sh/uv:0.11.3 AS uv

FROM python:${PYTHON_VERSION}-slim-trixie AS build
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable

FROM python:${PYTHON_VERSION}-slim-trixie AS runtime
ARG VERSION=dev
LABEL org.opencontainers.image.title="prj-ai-doc-extract" \
      org.opencontainers.image.description="Prj AI Doc Extract: generated from the skeletons catalog" \
      org.opencontainers.image.version="${VERSION}"
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY config ./config
COPY tests/cassettes ./tests/cassettes
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 VERSION=${VERSION}
# Static files are collected at build time (whitenoise serves them; the root file system stays read-only).
RUN APP_ENV=local python -m prj_ai_doc_extract.manage collectstatic --noinput --verbosity 0
ENV APP_ENV=prod
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
CMD ["uvicorn", "prj_ai_doc_extract.asgi:application", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header", "--no-access-log"]
