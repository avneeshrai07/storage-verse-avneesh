"""
Fixtures for tests that talk to a real PostgreSQL / Redis server.

Point them at servers with environment variables:

    TEST_POSTGRES_DSN=postgresql://postgres:postgres@localhost:5432/postgres
    TEST_REDIS_URL=redis://localhost:6379/0

Without a variable, the tests that need that server are skipped - unless
REQUIRE_INTEGRATION=1 (set in CI), where a missing server is a failure so a
broken CI job can never go green by skipping everything.

The Postgres user in TEST_POSTGRES_DSN must be able to CREATE ROLE and
CREATE SCHEMA (a superuser, as in the CI service container).
"""

from __future__ import annotations

import os

import pytest


def _server(env_var: str, what: str) -> str:
    value = os.environ.get(env_var)
    if value:
        return value
    if os.environ.get("REQUIRE_INTEGRATION"):
        pytest.fail(f"{env_var} is not set, but REQUIRE_INTEGRATION is: CI must provide a {what}")
    pytest.skip(f"{env_var} is not set - no {what} to test against")


@pytest.fixture(scope="session")
def pg_dsn() -> str:
    return _server("TEST_POSTGRES_DSN", "PostgreSQL server")


@pytest.fixture(scope="session")
def redis_url() -> str:
    return _server("TEST_REDIS_URL", "Redis server")
