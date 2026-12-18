from __future__ import annotations

import storage_verse_avneesh as sv


async def test_health_covers_every_category(fake_backend):
    sv.get_cache(fake_backend, url="fake://health")
    sv.get_secrets("env")

    report = await sv.health()

    assert report["ok"] is True
    assert {(c["category"], c["backend"]) for c in report["checks"]} == {
        ("cache", fake_backend),
        ("secrets", "env"),
    }


async def test_health_with_no_clients_is_ok():
    assert await sv.health() == {"ok": True, "checks": []}


async def test_connect_all_warms_up_every_client(fake_backend):
    sv.get_cache(fake_backend, url="fake://warm")
    await sv.connect_all()  # FakeStore.ping succeeds -> no error


async def test_close_all_closes_clients_in_every_category(fake_backend):
    cache = sv.get_cache(fake_backend, url="fake://close")
    secrets = sv.get_secrets("env")

    await sv.close_all()

    assert cache.closed
    assert sv.get_cache(fake_backend, url="fake://close") is not cache
    assert sv.get_secrets("env") is not secrets


async def test_creating_clients_never_connects_at_import_time():
    # get_database() must not open a pool: there's no database here, yet
    # creating the client succeeds because nothing is awaited.
    db = sv.get_database("postgres")
    assert db is sv.get_database("postgres")
