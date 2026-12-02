"""Typed settings shared by every environment (masterplan §5.2).

Values come from, in order of precedence: environment variables, then ``config/<APP_ENV>.env``, then the
defaults below. The defaults are the *safe* (prod-like) values, so a missing file never turns debug on.

Secrets are never written in the env files. A file may hold a reference (``secretsmanager:...``,
``ssm:...``, ``env:...``); in a deployed environment the platform injects the real value as an environment
variable, which wins. An unresolved reference becomes ``None`` and is listed in ``unresolved_secrets``;
call :meth:`AppSettings.require_secrets` at start-up so a deployed app fails fast instead of using it.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, ClassVar, Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "ci", "stg", "prod"]
DEPLOYED: frozenset[str] = frozenset({"ci", "stg", "prod"})
REFERENCE_PREFIXES = ("secretsmanager:", "ssm:", "env:", "${")


def config_dir() -> Path:
    """``APP_CONFIG_DIR``, or ``./config`` (the working directory is the project / image root)."""
    return Path(os.environ.get("APP_CONFIG_DIR", "config"))


def env_file(app_env: str) -> Path:
    return config_dir() / f"{app_env}.env"


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file_encoding="utf-8", extra="ignore", frozen=True)

    app_env: Environment = "prod"
    service_name: str = "prj-ai-doc-extract"
    version: str = Field(
        default="dev", description="Build version (git SHA), set by the image build"
    )
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["console", "json"] = "json"
    unresolved_secrets: tuple[str, ...] = ()

    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="before")
    @classmethod
    def _drop_secret_references(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        unresolved = []
        for name in cls.SECRET_FIELDS:
            for key in (name, name.upper()):
                value = data.get(key)
                if isinstance(value, str) and (value == "" or value.startswith(REFERENCE_PREFIXES)):
                    data[key] = None
                    if value:
                        unresolved.append(name)
        return {**data, "unresolved_secrets": tuple(sorted(set(unresolved)))}

    @model_validator(mode="after")
    def _deployed_invariants(self) -> Self:
        if self.app_env in DEPLOYED and self.debug:
            raise ValueError(f"debug must be off in {self.app_env}")
        return self

    @property
    def is_deployed(self) -> bool:
        return self.app_env in DEPLOYED

    def require_secrets(self) -> None:
        """Fail fast in a deployed environment when a secret reference was not injected."""
        missing = [name for name in self.SECRET_FIELDS if getattr(self, name) is None]
        if self.is_deployed and missing:
            raise RuntimeError(
                f"{self.app_env}: secrets not injected: {', '.join(missing)} "
                "(the platform must set them as environment variables)"
            )

    def secret(self, name: str) -> str | None:
        value = getattr(self, name)
        return value.get_secret_value() if isinstance(value, SecretStr) else None
