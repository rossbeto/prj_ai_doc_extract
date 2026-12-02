from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from prj_ai_doc_extract.config.app import DEV_SECRET_KEY, Settings, get_settings
from prj_ai_doc_extract.config.django import settings_module

ROOT = Path(__file__).resolve().parents[2]
ENVS = ["local", "ci", "stg", "prod"]
SECRETS = {"SECRET_KEY": "k" * 50, "DB_PASSWORD": "p", "REDIS_PASSWORD": "r"}


@pytest.fixture(autouse=True)
def _fresh_settings() -> None:
    get_settings.cache_clear()


@pytest.mark.parametrize("env", ENVS)
def test_every_environment_file_loads(monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    monkeypatch.setenv("APP_ENV", env)
    monkeypatch.setenv("APP_CONFIG_DIR", str(ROOT / "config"))
    settings = get_settings()
    assert settings.app_env == env
    assert settings.job_executor == "celery"
    if settings.is_deployed:
        assert settings.public_base_url.startswith("https://")
        assert settings.log_format == "json"
        assert set(settings.unresolved_secrets) == {"secret_key", "db_password", "redis_password"}
    assert settings.docs_enabled is (env != "prod")


def test_deployed_environments_reject_wildcard_hosts_and_plain_http() -> None:
    with pytest.raises(ValidationError, match=r"ALLOWED_HOSTS"):
        Settings(app_env="stg", public_base_url="https://x", allowed_hosts="*")
    with pytest.raises(ValidationError, match="https"):
        Settings(app_env="prod", public_base_url="http://x", allowed_hosts="x")


def test_lists_are_split_and_trimmed() -> None:
    settings = Settings(app_env="local", allowed_hosts=" a , b,", csrf_trusted_origins="https://a,")
    assert settings.hosts == ["a", "b"]
    assert settings.trusted_origins == ["https://a"]


def test_only_local_falls_back_to_the_development_key() -> None:
    assert Settings(app_env="local").django_secret_key == DEV_SECRET_KEY
    deployed = Settings(app_env="ci", public_base_url="https://x", allowed_hosts="x")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        _ = deployed.django_secret_key
    assert (
        Settings(
            app_env="ci", public_base_url="https://x", secret_key=SecretStr("s")
        ).django_secret_key
        == "s"
    )


def test_broker_url() -> None:
    assert Settings(app_env="local", redis_host="r", redis_port=1).broker_url == "redis://r:1/0"
    with_password = Settings(
        app_env="local", redis_host="r", redis_port=1, redis_password=SecretStr("pw")
    )
    assert with_password.broker_url == "redis://:pw@r:1/0"


def test_the_settings_module_follows_app_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "stg")
    assert settings_module() == "prj_ai_doc_extract.settings.stg"
    monkeypatch.setenv("APP_ENV", "qa")
    with pytest.raises(RuntimeError, match="APP_ENV"):
        settings_module()


def django_settings(env: str, **extra: str) -> subprocess.CompletedProcess[str]:
    """Import ``settings.<env>`` in a fresh interpreter (settings modules act at import time)."""
    code = (
        "import json, django; from django.conf import settings as s; django.setup(); "
        "print(json.dumps([s.DEBUG, s.SECURE_SSL_REDIRECT, s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, "
        "s.SECURE_HSTS_SECONDS, s.SECURE_HSTS_PRELOAD, s.ALLOWED_HOSTS]))"
    )
    env_vars = {k: v for k, v in os.environ.items() if k not in SECRETS}
    env_vars |= {
        "APP_ENV": env,
        "APP_CONFIG_DIR": str(ROOT / "config"),
        "DJANGO_SETTINGS_MODULE": f"prj_ai_doc_extract.settings.{env}",
    }
    return subprocess.run(
        [sys.executable, "-c", code],
        env=env_vars | extra,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("env", "hsts", "preload"),
    [("ci", 3600, False), ("stg", 86400, False), ("prod", 31536000, True)],
)
def test_deployed_django_settings_are_secure(env: str, hsts: int, preload: bool) -> None:
    result = django_settings(env, **SECRETS)
    assert result.returncode == 0, result.stderr
    debug, ssl, session, csrf, seconds, hsts_preload, hosts = __import__("json").loads(
        result.stdout.splitlines()[-1]
    )
    assert (debug, ssl, session, csrf, seconds, hsts_preload) == (
        False,
        True,
        True,
        True,
        hsts,
        preload,
    )
    assert hosts
    assert "*" not in hosts


def test_deployed_django_settings_refuse_to_start_without_secrets() -> None:
    result = django_settings("prod")
    assert result.returncode != 0
    assert "secrets not injected" in result.stderr


def test_local_django_settings() -> None:
    result = django_settings("local")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1].startswith("[true, false, false, false, 0, false")


def test_a_deployed_stage_refuses_the_local_provider() -> None:
    with pytest.raises(ValidationError, match="no local model server"):
        Settings(
            app_env="stg", public_base_url="https://x", allowed_hosts="x", llm_provider="local"
        )
    assert Settings(app_env="local", llm_provider="local").llm.model_id == "qwen3:8b"
