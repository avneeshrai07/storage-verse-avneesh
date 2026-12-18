from __future__ import annotations

import pytest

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


# ── storage_lifespan: startup and shutdown as one FastAPI lifespan ──────

async def test_storage_lifespan_connects_on_startup_and_closes_on_shutdown(fake_backend):
    store = sv.get_cache(fake_backend, url="fake://lifespan")
    seen = []

    async with sv.storage_lifespan(app=object()):
        seen.append(store.closed)
    seen.append(store.closed)

    assert seen == [False, True]


async def test_storage_lifespan_closes_even_if_the_app_fails(fake_backend):
    store = sv.get_cache(fake_backend, url="fake://lifespan-fail")
    with pytest.raises(RuntimeError):
        async with sv.storage_lifespan():
            raise RuntimeError("app crashed")
    assert store.closed


async def test_storage_lifespan_fails_startup_when_a_backend_is_unreachable(fake_backend, monkeypatch):
    store = sv.get_cache(fake_backend, url="fake://lifespan-down")

    async def down():
        raise ConnectionError("no")

    monkeypatch.setattr(store, "ping", down)
    with pytest.raises(sv.StorageConnectionError):
        async with sv.storage_lifespan():
            raise AssertionError("the app must not start")
    assert store.closed                       # and nothing is left open


async def test_storage_lifespan_can_skip_the_warm_up(fake_backend, monkeypatch):
    store = sv.get_cache(fake_backend, url="fake://lifespan-lazy")
    pinged = []

    async def ping():
        pinged.append(1)
        return True

    monkeypatch.setattr(store, "ping", ping)
    async with sv.storage_lifespan(connect=False):
        pass
    assert pinged == [] and store.closed


async def test_storage_lifespan_works_as_a_fastapi_lifespan_argument():
    # FastAPI calls lifespan(app) and enters the result
    async with sv.storage_lifespan(object()):
        pass
