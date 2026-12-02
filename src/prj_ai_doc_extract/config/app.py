"""This service's typed settings: the shared AppSettings plus HTTP, database, broker and job values.

Django's settings modules (``prj_ai_doc_extract.settings.*``) read from here, so every environment file is
validated by one typed model, exactly as in the FastAPI template.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import ClassVar, Literal, Self

from pydantic import Field, SecretStr, model_validator

from prj_ai_doc_extract.config.base import AppSettings, env_file
from prj_ai_doc_extract.llm.client import LlmConfig

DEV_SECRET_KEY = "django-insecure-local-development-only"  # noqa: S105 - refused outside local (below)


class Settings(AppSettings):
    public_base_url: str = ""
    allowed_hosts: str = Field(
        default="", description="Comma-separated host names; never * when deployed"
    )
    csrf_trusted_origins: str = ""
    docs_enabled: bool = False
    secret_key: SecretStr | None = None
    db_host: str = "127.0.0.1"
    db_port: int = 12532
    db_name: str = "prj_ai_doc_extract"
    db_user: str = "prj_ai_doc_extract"
    db_password: SecretStr | None = None
    db_conn_max_age: int = Field(default=60, ge=0)
    job_executor: Literal["celery", "db", "inline"] = "celery"
    job_lease_seconds: int = Field(default=300, ge=10)
    # The model, per stage (masterplan §2.5): recorded in local/ci, live in stg/prod
    llm_provider: Literal["anthropic", "bedrock", "local"] = "anthropic"
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    llm_max_tokens: int = Field(default=16000, ge=256)
    llm_mode: Literal["live", "recorded", "record"] = "live"
    llm_cassette_dir: Path = Path("tests/cassettes")
    llm_cassette: str = "extract"
    aws_region: str = "eu-north-1"
    # provider=local (D-90): a model server on this machine; never in stg/prod
    llm_local_base_url: str = "http://127.0.0.1:11434"
    llm_local_model: str = "qwen3:8b"
    llm_local_max_tokens: int = Field(default=2048, ge=64)
    llm_local_think: bool = False
    llm_local_json: Literal["ollama", "prompt"] = "ollama"
    llm_local_timeout_s: float = Field(default=300.0, ge=5)
    anthropic_api_key: SecretStr | None = None
    review_min_confidence: float = Field(default=0.85, ge=0, le=1)
    redis_host: str = "127.0.0.1"
    redis_port: int = 12579
    redis_password: SecretStr | None = None

    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("secret_key", "db_password", "redis_password")

    @model_validator(mode="after")
    def _http_invariants(self) -> Self:
        if self.is_deployed:
            if "*" in self.hosts:
                raise ValueError(f"ALLOWED_HOSTS must not be * in {self.app_env}")
            if not self.public_base_url.startswith("https://"):
                raise ValueError(f"PUBLIC_BASE_URL must be https in {self.app_env}")
        if self.is_deployed and self.llm_provider == "local":
            raise ValueError(
                f"{self.app_env} has no local model server: LLM_PROVIDER must be anthropic or bedrock"
            )
        if self.app_env == "prod" and self.llm_mode != "live":
            raise ValueError("prod calls the real model: LLM_MODE must be live")
        return self

    @property
    def llm(self) -> LlmConfig:
        return LlmConfig(
            model=self.llm_model,
            effort=self.llm_effort,
            max_tokens=self.llm_max_tokens,
            provider=self.llm_provider,
            mode=self.llm_mode,
            cassette_dir=self.llm_cassette_dir,
            cassette=self.llm_cassette,
            aws_region=self.aws_region,
            local_base_url=self.llm_local_base_url,
            local_model=self.llm_local_model,
            local_max_tokens=self.llm_local_max_tokens,
            local_think=self.llm_local_think,
            local_json=self.llm_local_json,
            local_timeout_s=self.llm_local_timeout_s,
        )

    def require_secrets(self) -> None:
        """The base secrets, plus the model key only when this stage calls the Anthropic API live."""
        super().require_secrets()
        if (
            self.is_deployed
            and self.llm_mode == "live"
            and self.llm_provider == "anthropic"
            and self.anthropic_api_key is None
        ):
            raise RuntimeError(f"{self.app_env}: secrets not injected: anthropic_api_key")

    @property
    def hosts(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def trusted_origins(self) -> list[str]:
        return [o.strip() for o in self.csrf_trusted_origins.split(",") if o.strip()]

    @property
    def django_secret_key(self) -> str:
        """The injected key; only ``local`` may fall back to the development key."""
        key = self.secret("secret_key")
        if key:
            return key
        if self.is_deployed:
            raise RuntimeError(f"{self.app_env}: SECRET_KEY is not injected")
        return DEV_SECRET_KEY

    @property
    def broker_url(self) -> str:
        password = self.secret("redis_password")
        auth = f":{password}@" if password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/0"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Settings for ``APP_ENV`` (default ``local``), read from ``config/<APP_ENV>.env``."""
    app_env = os.environ.get("APP_ENV", "local")
    return Settings(_env_file=env_file(app_env))  # type: ignore[call-arg]
