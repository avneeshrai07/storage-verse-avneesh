from __future__ import annotations

import asyncio

import pytest

from storage_verse_avneesh import StorageLockError
from storage_verse_avneesh.cache.memory.memory_backend import MemoryStore


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def mem():
    return MemoryStore()


# ── JSON ─────────────────────────────────────────────────────

async def test_json_round_trip(mem):
    value = {"name": "A", "tags": ["x", "y"], "n": 1.5, "ok": True, "none": None}
    await mem.set_json("user:1", value)
    assert await mem.get_json("user:1") == value
    assert await mem.get("user:1") == '{"name":"A","tags":["x","y"],"n":1.5,"ok":true,"none":null}'


async def test_get_json_of_a_missing_key_is_none(mem):
    assert await mem.get_json("nope") is None


async def test_set_json_takes_a_ttl():
    clock = Clock()
    mem = MemoryStore(clock=clock)
    await mem.set_json("k", [1, 2], ttl_seconds=5)
    clock.now = 6
    assert await mem.get_json("k") is None


# ── get_or_set ───────────────────────────────────────────────

async def test_get_or_set_loads_once_then_serves_from_the_cache(mem):
    calls = []

    async def loader():
        calls.append(1)
        return "loaded"

    assert await mem.get_or_set("k", loader, ttl_seconds=60) == "loaded"
    assert await mem.get_or_set("k", loader, ttl_seconds=60) == "loaded"
    assert len(calls) == 1
    assert await mem.get("k") == "loaded"


async def test_get_or_set_accepts_a_plain_function(mem):
    assert await mem.get_or_set("k", lambda: "sync") == "sync"


async def test_get_or_set_with_json_stores_structures(mem):
    assert await mem.get_or_set("k", lambda: {"a": [1]}, json=True) == {"a": [1]}
    assert await mem.get_or_set("k", lambda: {"never": "called"}, json=True) == {"a": [1]}


async def test_get_or_set_does_not_cache_none_as_a_string(mem):
    assert await mem.get_or_set("k", lambda: None) is None
    assert await mem.get("k") is None


async def test_get_or_set_caches_none_when_json(mem):
    calls = []
    assert await mem.get_or_set("k", lambda: calls.append(1), json=True) is None
    assert await mem.get_or_set("k", lambda: calls.append(1), json=True) is None
    assert len(calls) == 1


async def test_a_failing_loader_caches_nothing_and_raises(mem):
    def boom():
        raise RuntimeError("db down")

    with pytest.raises(RuntimeError, match="db down"):
        await mem.get_or_set("k", boom)
    assert await mem.get("k") is None
    assert await mem.get_or_set("k", lambda: "recovered") == "recovered"


async def test_stampede_only_one_caller_runs_the_loader(mem):
    calls = []

    async def slow_loader():
        calls.append(1)
        await asyncio.sleep(0.05)
        return "value"

    results = await asyncio.gather(*(mem.get_or_set("hot", slow_loader, ttl_seconds=60) for _ in range(50)))

    assert results == ["value"] * 50
    assert len(calls) == 1


async def test_different_keys_load_in_parallel(mem):
    running = peak = 0

    async def loader():
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1
        return "v"

    await asyncio.gather(*(mem.get_or_set(f"k{i}", loader) for i in range(5)))
    assert peak == 5


async def test_a_lock_held_by_another_process_makes_get_or_set_wait_for_its_result(mem):
    # another process holds the loader lock and fills the key shortly after
    await mem.set_if_absent("lock:k", "other-process", ttl_seconds=30)

    async def other_process_finishes():
        await asyncio.sleep(0.1)
        await mem.set("k", "from-the-other-process")
        await mem.delete("lock:k")

    async def loader():
        raise AssertionError("must not run: the other process fills the key")

    filler = asyncio.ensure_future(other_process_finishes())
    assert await mem.get_or_set("k", loader, lock_wait=2) == "from-the-other-process"
    await filler


async def test_get_or_set_loads_anyway_when_the_lock_wait_runs_out(mem):
    await mem.set_if_absent("lock:k", "stuck-process", ttl_seconds=30)
    assert await mem.get_or_set("k", lambda: "loaded-anyway", lock_wait=0.1) == "loaded-anyway"


async def test_get_or_set_without_the_lock_ignores_foreign_locks(mem):
    await mem.set_if_absent("lock:k", "other", ttl_seconds=30)
    assert await mem.get_or_set("k", lambda: "v", lock=False) == "v"


async def test_get_or_set_leaves_no_state_behind(mem):
    await mem.get_or_set("k", lambda: "v")
    assert mem.__dict__.get("_flights") == {}
    assert not await mem.exists("lock:k")


# ── locks ────────────────────────────────────────────────────

async def test_lock_is_exclusive(mem):
    inside = peak = 0

    async def worker():
        nonlocal inside, peak
        async with mem.lock("job"):
            inside += 1
            peak = max(peak, inside)
            await asyncio.sleep(0.01)
            inside -= 1

    await asyncio.gather(*(worker() for _ in range(8)))
    assert peak == 1


async def test_lock_is_released_even_if_the_block_raises(mem):
    with pytest.raises(RuntimeError):
        async with mem.lock("job"):
            raise RuntimeError("boom")
    async with mem.lock("job", wait=0):
        pass


async def test_lock_times_out_when_held(mem):
    async with mem.lock("job"):
        with pytest.raises(StorageLockError, match="could not acquire lock 'job'"):
            async with mem.lock("job", wait=0.05):
                raise AssertionError("must not get in")


async def test_lock_expires_on_its_own_if_the_holder_dies():
    clock = Clock()
    mem = MemoryStore(clock=clock)
    dead = mem.lock("job", ttl_seconds=10)
    await dead.acquire()                      # ... and never releases
    clock.now = 11
    async with mem.lock("job", wait=0):
        pass


async def test_a_lock_never_releases_someone_elses(mem):
    clock = Clock()
    mem = MemoryStore(clock=clock)
    first = mem.lock("job", ttl_seconds=10)
    await first.acquire()
    clock.now = 11                            # first's lock expired...
    second = mem.lock("job", ttl_seconds=10)
    await second.acquire()                    # ...and second took it
    await first.release()                     # first must not free second's lock
    with pytest.raises(StorageLockError):
        await mem.lock("job", wait=0).acquire()
    await second.release()
    await mem.lock("job", wait=0).acquire()
