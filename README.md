# storage-verse-avneesh

Async storage router across Redis, Upstash, and future backends (SQL,
document stores, ...).

Unlike an LLM call (one shape: prompt in, text out), storage operations are
heterogeneous — `get`, `set`, `incr`, `delete` all return different native
types. So instead of one `Router.get_response(...)` wrapping every call in a
uniform envelope, this library gives you a small, cached **client per
backend** that returns plain Python types and raises typed exceptions on
failure.

## Install

```bash
pip install "storage-verse-avneesh[redis]"     # Redis only
pip install "storage-verse-avneesh[upstash]"   # Upstash only
pip install "storage-verse-avneesh[all]"       # both
```

## Usage

```python
import asyncio
from storage_verse_avneesh import get_store

async def main():
    store = get_store("redis", url="redis://localhost:6379/0")

    await store.set("greeting", "hello", ttl_seconds=60)
    print(await store.get("greeting"))     # "hello"
    print(await store.incr("visits"))      # 1
    await store.delete("greeting")

asyncio.run(main())
```

For Upstash: `get_store("upstash", url="...", token="...")` (both from the
Upstash console).

## Connection reuse

Call `get_store(name, **config)` from anywhere in your codebase — you don't
need to construct a client once and pass it around manually. The first call
for a given `(name, config)` pair constructs the backend (and its
connection pool); every later call with the *same* name and config, from
any module, returns that exact same cached instance instead of reconnecting:

```python
# file_a.py
store = get_store("redis", url=REDIS_URL)

# file_b.py — same instance as file_a.py, no new connection made
store = get_store("redis", url=REDIS_URL)
```

Each backend's underlying client also pools connections internally
(`redis-py`'s async client, Upstash's HTTP client), so concurrent calls
through the same cached instance don't open a new connection per operation
either — reuse happens at both the instance level (this library's cache)
and the transport level (the backend's own client).

Call `await close_all()` once, on app shutdown, to close every cached
backend and clear the cache.

## Discovering backends

```python
import storage_verse_avneesh as sv

sv.help()                    # documents list_backends(), backend_info(), get_store()
sv.list_backends()           # [{"name": "redis", "display_name": "Redis", "category": "cache"}, ...]
sv.backend_info("upstash")   # what it needs to construct, and what it supports
```

`backend_info(name)` tells you what a backend needs (e.g. `redis` needs
`url`; `upstash` needs `url` and `token`) and what it supports — e.g.
`upstash` has no pub/sub or multi-command transactions, since its REST
protocol has no persistent connection for either. Raises
`BackendNotFoundError` for an unknown `name`.

## Registered backends

| `name`    | Category | Notes                                               |
|-----------|----------|------------------------------------------------------|
| `redis`   | cache    | pub/sub and transactions supported                   |
| `upstash` | cache    | no pub/sub, no multi-command transactions (REST-only) |

## The `CacheBackend` protocol

Every key-value backend implements the same structural interface
([`protocols.py`](src/storage_verse_avneesh/protocols.py)):

```python
async def get(self, key: str) -> Optional[str]: ...
async def set(self, key: str, value: str, ttl_seconds: Optional[int] = None) -> bool: ...
async def delete(self, key: str) -> int: ...
async def exists(self, key: str) -> bool: ...
async def expire(self, key: str, ttl_seconds: int) -> bool: ...
async def incr(self, key: str, amount: int = 1) -> int: ...
async def ping(self) -> bool: ...
async def close(self) -> None: ...
```

This is why `redis` and `upstash` are genuinely interchangeable for
key-value use — code written against `CacheBackend` works with either.
Future backends outside the key-value shape (SQL, document stores) will get
their own protocol rather than being forced into this one.

## Exceptions

All exceptions inherit from `StorageError`:

- `BackendNotFoundError` — `name` isn't registered.
- `StorageConnectionError` — a backend couldn't be reached (connect/ping failure).
- `StorageOperationError` — a specific operation (get/set/...) failed.

## Development

```bash
pip install -e ".[dev]"
pytest
```
