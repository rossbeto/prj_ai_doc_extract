"""A real Postgres and Redis (Testcontainers) for the tests Postgres decides: row locks, SKIP LOCKED, concurrency.

The unit-test settings (SQLite) are switched to the container before pytest-django creates the test database.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer


@pytest.fixture(scope="session")
def postgres() -> Iterator[PostgresContainer]:
    with PostgresContainer(
        "postgres:18", username="test", password="test-only", dbname="jobs", driver=None
    ) as pg:
        yield pg


@pytest.fixture(scope="session")
def django_db_modify_db_settings(postgres: PostgresContainer) -> None:
    from django.conf import settings  # noqa: PLC0415
    from django.db import connections  # noqa: PLC0415

    # In place: Django's connection handler (and every thread's new connection) shares this dict.
    settings.DATABASES["default"].update(
        {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": postgres.get_container_host_ip(),
            "PORT": str(postgres.get_exposed_port(5432)),
            "NAME": "jobs",
            "USER": "test",
            "PASSWORD": "test-only",
            "CONN_MAX_AGE": 0,
        }
    )
    settings.DATABASES["default"]["TEST"]["NAME"] = "test_jobs"
    # pytest-django may already hold a (SQLite) wrapper for this thread: drop it, the next one is built from above.
    connections["default"].close()
    del connections["default"]


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    with RedisContainer("redis:8") as redis:
        yield f"redis://{redis.get_container_host_ip()}:{redis.get_exposed_port(6379)}/0"
