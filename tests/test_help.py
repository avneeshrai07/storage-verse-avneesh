from __future__ import annotations

import pytest

import storage_verse_avneesh as sv
from storage_verse_avneesh.exceptions import BackendNotFoundError
from storage_verse_avneesh.lifecycle import CATEGORIES


def test_list_backends_lists_every_available_backend():
    names = {(e["category"], e["name"]) for e in sv.list_backends() if e["available"]}
    expected = {(cat, name) for cat, reg in CATEGORIES.items() for name in reg.names()}
    assert names == expected


def test_list_backends_filters_by_category():
    assert {e["category"] for e in sv.list_backends("cache")} == {"cache"}


def test_list_backends_rejects_unknown_category():
    with pytest.raises(ValueError, match="Unknown category"):
        sv.list_backends("queues")


def test_list_backends_entries_have_display_name():
    for entry in sv.list_backends():
        assert entry["display_name"]


@pytest.mark.parametrize("name,category", [
    ("redis", "cache"),
    ("upstash", "cache"),
    ("postgres", "databases"),
    ("neon", "databases"),
    ("env", "secrets"),
])
def test_backend_info_reports_category(name, category):
    assert sv.backend_info(name)["category"] == category


def test_backend_info_with_wrong_category_raises():
    with pytest.raises(BackendNotFoundError):
        sv.backend_info("redis", category="databases")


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


def test_backend_info_includes_description_and_notes():
    info = sv.backend_info("env")
    assert info["description"]
    assert info["notes"]


def test_help_mentions_every_entry_point(capsys):
    sv.help()
    output = capsys.readouterr().out
    for text in ("get_cache(", "get_database(", "get_secrets(", "connect_all()", "health(", "close_all()",
                 "list_backends(", "backend_info("):
        assert text in output
    assert "get_store" not in output
