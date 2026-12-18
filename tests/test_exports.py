from __future__ import annotations

import storage_verse_avneesh as sv


def test_every_name_in_all_is_importable():
    for name in sv.__all__:
        assert hasattr(sv, name), name


def test_one_entry_point_per_category():
    for name in ("get_cache", "get_database", "get_secrets"):
        assert name in sv.__all__


def test_old_get_store_is_gone():
    assert not hasattr(sv, "get_store")
