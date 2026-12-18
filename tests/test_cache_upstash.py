from __future__ import annotations

import asyncio

import httpx
import pytest

from storage_verse_avneesh import StorageOperationError, StorageUnavailableError, get_cache
from storage_verse_avneesh.cache.upstash import upstash_backend

URL, TOKEN = "https://example.upstash.io", "t0ken"


class StubUpstash:
    def __init__(self, error=None, delay=0.0):
        self.error, self.delay, self.calls, self.closed = error, delay, 0, False

    async def get(self, key):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return "ok"

    async def close(self):
        self.closed = True


def _stubbed(monkeypatch, alias, stub=None, **config):
    cache = get_cache("upstash", url=URL, token=TOKEN, alias=alias, **config)
    made = []

    def make():
        made.append(stub or StubUpstash())
        return made[-1]

    monkeypatch.setattr(cache, "_make_client", make)
    return cache, made


def test_upstash_retries_and_timeout_defaults(monkeypatch):
    seen = {}

    class Capture:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr(upstash_backend, "_UpstashClient", Capture)
    cache = get_cache("upstash", url=URL, token=TOKEN, alias="defaults")
    cache._client
    assert seen["rest_retries"] == 3 and seen["rest_retry_interval"] == 0.5
    assert seen["url"] == URL and seen["token"] == TOKEN
    assert cache._operation_timeout == 10.0


def test_upstash_settings_can_be_overridden(monkeypatch):
    seen = {}
    monkeypatch.setattr(upstash_backend, "_UpstashClient", lambda **kw: seen.update(kw))
    cache = get_cache("upstash", url=URL, token=TOKEN, alias="custom", rest_retries=0, operation_timeout=2)
    cache._client
    assert seen["rest_retries"] == 0 and cache._operation_timeout == 2


async def test_a_hung_request_times_out_instead_of_waiting_forever(monkeypatch):
    cache, _ = _stubbed(monkeypatch, "hung", StubUpstash(delay=5), operation_timeout=0.05)
    with pytest.raises(StorageOperationError, match="upstash GET 'k' failed"):
        await cache.get("k")


async def test_client_is_rebuilt_on_a_new_event_loop(monkeypatch):
    cache, made = _stubbed(monkeypatch, "loops")
    await cache.get("k")
    await asyncio.get_running_loop().run_in_executor(None, lambda: asyncio.run(cache.get("k")))
    assert len(made) == 2


async def test_close_really_closes_the_http_client(monkeypatch):
    cache, made = _stubbed(monkeypatch, "closing")
    await cache.get("k")
    await cache.close()
    assert made[0].closed


async def test_breaker_opens_on_transport_errors(monkeypatch):
    stub = StubUpstash(error=httpx.ConnectError("no route"))
    cache, _ = _stubbed(monkeypatch, "breaker", stub, breaker_threshold=2)
    for _ in range(2):
        with pytest.raises(StorageOperationError):
            await cache.get("k")
    with pytest.raises(StorageUnavailableError):
        await cache.get("k")
    assert stub.calls == 2


async def test_non_transport_errors_do_not_trip_the_breaker(monkeypatch):
    stub = StubUpstash(error=ValueError("ERR wrong type"))
    cache, _ = _stubbed(monkeypatch, "valerr", stub, breaker_threshold=2)
    for _ in range(4):
        with pytest.raises(StorageOperationError):
            await cache.get("k")
    assert stub.calls == 4
