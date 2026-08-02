from __future__ import annotations

import pytest

import storage_verse_avneesh as sv
from storage_verse_avneesh.exceptions import BackendNotFoundError
from storage_verse_avneesh.registry import list_backends as registry_list_backends


def test_list_backends_lists_every_registered_backend():
    names = {entry["name"] for entry in sv.list_backends()}
    assert names == set(registry_list_backends())


def test_list_backends_entries_have_display_name_and_category():
    for entry in sv.list_backends():
        assert entry["display_name"]
        assert entry["category"] in {"cache", "database"}


def test_redis_and_upstash_are_cache_category():
    for name in ("redis", "upstash"):
        assert sv.backend_info(name)["category"] == "cache"


def test_postgres_is_database_category():
    assert sv.backend_info("postgres")["category"] == "database"


def test_backend_info_raises_for_unknown_name():
    with pytest.raises(BackendNotFoundError):
        sv.backend_info("does-not-exist")


def test_backend_info_redis_supports_pubsub_and_transactions():
    info = sv.backend_info("redis")
    assert info["supports_pubsub"] is True
    assert info["supports_transactions"] is True


def test_backend_info_upstash_does_not_support_pubsub_or_transactions():
    info = sv.backend_info("upstash")
    assert info["supports_pubsub"] is False
    assert info["supports_transactions"] is False


def test_help_runs_and_mentions_public_callables(capsys):
    sv.help()
    output = capsys.readouterr().out

    assert "list_backends()" in output
    assert "backend_info(name)" in output
    assert "get_store(name" in output
