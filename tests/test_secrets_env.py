from __future__ import annotations

import pytest

from storage_verse_avneesh import SecretNotFoundError, SecretsBackend, get_secrets


async def test_get_reads_environment_at_call_time(monkeypatch):
    secrets = get_secrets("env")
    monkeypatch.setenv("SV_TEST_TOKEN", "abc")  # set after the client exists
    assert await secrets.get("SV_TEST_TOKEN") == "abc"


async def test_get_returns_default_when_missing(monkeypatch):
    monkeypatch.delenv("SV_TEST_MISSING", raising=False)
    secrets = get_secrets("env")
    assert await secrets.get("SV_TEST_MISSING") is None
    assert await secrets.get("SV_TEST_MISSING", "fallback") == "fallback"


async def test_require_raises_secret_not_found(monkeypatch):
    monkeypatch.delenv("SV_TEST_MISSING", raising=False)
    secrets = get_secrets("env")
    with pytest.raises(SecretNotFoundError, match="'SV_TEST_MISSING' is not set"):
        await secrets.require("SV_TEST_MISSING")


async def test_empty_value_counts_as_set(monkeypatch):
    monkeypatch.setenv("SV_TEST_EMPTY", "")
    assert await get_secrets("env").require("SV_TEST_EMPTY") == ""


async def test_prefix_namespaces_every_lookup(monkeypatch):
    monkeypatch.setenv("MYAPP_DB_PASSWORD", "s3cret")
    secrets = get_secrets("env", prefix="MYAPP_")
    assert await secrets.require("DB_PASSWORD") == "s3cret"


def test_same_prefix_returns_same_client():
    assert get_secrets("env", prefix="A_") is get_secrets("env", prefix="A_")
    assert get_secrets("env", prefix="A_") is not get_secrets("env", prefix="B_")


def test_unknown_config_is_rejected():
    with pytest.raises(ValueError, match="only 'prefix'"):
        get_secrets("env", url="nope")


def test_env_backend_satisfies_protocol():
    assert isinstance(get_secrets("env"), SecretsBackend)


def test_secret_not_found_is_a_key_error():
    assert issubclass(SecretNotFoundError, KeyError)
