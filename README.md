# storage-verse-avneesh

Async cache, database and secrets clients for Python projects — one entry
point per category, set up once and reused everywhere.

```python
from storage_verse_avneesh import get_cache, get_database, get_secrets

secrets = get_secrets("env")
cache   = get_cache("redis", url=REDIS_URL)
db      = get_database("postgres")
```

Your project creates its clients **once**, in one file, and imports them
anywhere. The library owns the connection pools: nothing connects at import
time, the first awaited call opens the pool, and the same arguments always
return the same client — so there's never a second pool by accident.

- **Reconnects by itself.** Dropped connections are replaced; a dead backend
  fails fast (circuit breaker) instead of stalling every request.
- **Cache extras built in.** JSON values, `get_or_set` with stampede
  protection, locks, and a key prefix.
- **Easy to test.** An in-memory cache backend, `override()` and pytest fixtures.

## Install

```bash
pip install "storage-verse-avneesh[redis]"     # Redis
pip install "storage-verse-avneesh[upstash]"   # Upstash
pip install "storage-verse-avneesh[database]"  # PostgreSQL (asyncpg)
pip install "storage-verse-avneesh[all]"       # everything
```

Straight from GitHub (extras go in the requirement, `requirements.txt` style):

```bash
pip install "storage-verse-avneesh[redis,database] @ git+https://github.com/avneeshrai07/storage-verse-avneesh.git"
```

Without the extra for the backend you use, the driver (`asyncpg`, `redis`,
`upstash-redis`) isn't installed and the backend reports itself unavailable.

The `env` secrets backend needs no extra. Install only what you use:
`import storage_verse_avneesh` works with any subset, and asking for a
backend whose dependency is missing raises `BackendUnavailableError` with
the exact `pip install` command.

## Using it in a project

```
myproject/
  app/
    storage_configs.py   <- the ONLY file that touches storage-verse-avneesh
    main.py              <- startup / shutdown
    services/
      user_service.py    <- imports clients from storage_configs
```

**`app/storage_configs.py`**

```python
import os
from storage_verse_avneesh import get_cache, get_database, get_secrets

secrets = get_secrets("env")
cache   = get_cache("redis", url=os.environ["REDIS_URL"])
db      = get_database("postgres")   # or dsn=/host=/user=...; falls back to DATABASE_URL / DB_* env vars
```

**`app/services/user_service.py`** — no setup, no connection handling:

```python
from app.storage_configs import cache, db

async def get_user(user_id: int):
    if cached := await cache.get(f"user:{user_id}"):
        return cached
    return await db.fetchrow("SELECT * FROM users WHERE id = $1", user_id)
```

**`app/main.py`** — warm-up at startup, a health endpoint, and clean shutdown:

```python
from dotenv import load_dotenv
from fastapi import FastAPI

load_dotenv()

import storage_verse_avneesh as sv
import app.storage_configs  # noqa: F401  -- creates the clients

app = FastAPI(lifespan=sv.storage_lifespan)   # connect_all() at startup, close_all() at shutdown

@app.get("/healthz")
async def healthz():
    return await sv.health()
```

To add your own startup code, wrap the helper instead of passing it directly:

```python
@asynccontextmanager
async def lifespan(app):
    async with sv.storage_lifespan(app):   # connect_all() ... close_all()
        ...                                # your startup
        yield
        ...                                # your shutdown
```

`storage_lifespan(app, connect=False)` keeps connections lazy but still closes cleanly.

## Entry points

| Call | Returns |
|---|---|
| `get_cache(name, *, alias=None, **config)` | a `CacheBackend` (get/set/delete/incr/rpush/…) |
| `get_database(name, *, alias=None, **config)` | a `SQLDatabase` (execute/fetch/fetchrow/fetchval/transaction) |
| `get_secrets(name, *, alias=None, **config)` | a `SecretsBackend` (get/require) |

- **Names autocomplete** in editors (`"redis"`, `"upstash"`, `"memory"`,
  `"postgres"`, `"neon"`, `"env"`); any other registered name works too.
  Return types are the protocols (`CacheBackend`, `SQLDatabase`,
  `SecretsBackend`), so code written against them works with any backend.
- **Same arguments → same client.** Call it again anywhere and you get the
  instance created first, with its pool.
- **`alias="..."`** gives a separate client even with identical config
  (e.g. isolated pools for sessions and rate limits). Reusing an alias with
  different config raises `StorageConfigError`.
- **Fork-safe.** A forked worker (`gunicorn --preload`, Celery prefork)
  never reuses its parent's connections; it builds its own on first use.

## Lifecycle

| Call | What it does |
|---|---|
| `await connect_all()` | Opens every created client now, so misconfiguration fails at startup. Raises `StorageConnectionError` naming each client that failed. Optional — without it, pools open lazily. |
| `await health(timeout=5.0)` | Pings every client concurrently. Never raises: returns `{"ok": bool, "checks": [{category, backend, alias, ok, latency_ms, error}]}`. |
| `await close_all()` | Closes every client in every category. Call once on shutdown. |
| `storage_lifespan` | All of the above as one FastAPI/ASGI lifespan: `connect_all()` at startup, `close_all()` at shutdown (also if startup fails). |

## Backends

| Category | `name` | Install extra | Notes |
|---|---|---|---|
| cache | `redis` | `redis` | needs `url`; pooled, retries, health checks (below) |
| cache | `upstash` | `upstash` | needs `url`, `token`; REST-based, no pub/sub or transactions |
| cache | `memory` | — | in-process, no server; for tests and local runs |
| databases | `postgres` | `database` | arguments and/or env vars (below) |
| databases | `neon` | `database` | Neon provider: Postgres with Neon defaults; reads `NEON_DATABASE_URL` |
| secrets | `env` | — | reads `os.environ`; optional `prefix` |

### Cache

```python
await cache.set("greeting", "hello", ttl_seconds=60)
await cache.get("greeting")              # "hello"
await cache.incr("visits")               # 1
await cache.rpush("recent", "a", "b")    # bounded rolling windows:
await cache.ltrim("recent", -100, -1)    #   push, trim to last N,
await cache.lrange("recent", 0, -1)      #   read back
```

All methods are `async`. Keys and values are strings.

| Method | Returns |
|---|---|
| `get(key)` | the value, or `None` |
| `set(key, value, ttl_seconds=None)` | `True` |
| `delete(key)` / `exists(key)` / `expire(key, ttl_seconds)` | count / `bool` / `bool` |
| `incr(key, amount=1)` | the new integer value |
| `rpush(key, *values)` / `ltrim(key, start, stop)` / `lrange(key, start, stop)` | list length / `bool` / list (ranges include the end, like Redis) |
| `ping()` / `close()` | `bool` / — |
| `set_json` / `get_json` / `get_or_set` / `lock` | see below |

**Settings** (all optional unless marked):

| Setting | Backend | Default | What it does |
|---|---|---|---|
| `url` (required) | redis | — | `redis://` or `rediss://` URL |
| `url`, `token` (required) | upstash | — | from the Upstash console |
| `prefix` | all | none | prepended to every key |
| `max_connections`, `timeout` | redis | 50, 20s | pool size; how long a caller waits when all are busy |
| `health_check_interval` | redis | 30s | idle connections are pinged before reuse |
| `socket_connect_timeout`, `socket_timeout` | redis | 5s, 10s | connect / read timeouts |
| `retry` | redis | 3 attempts | a redis-py `Retry`; `None` turns retries off |
| `rest_retries`, `rest_retry_interval` | upstash | 3, 0.5s | failed request retries |
| `operation_timeout` | upstash, redis | 10s, none | overall limit per command |
| `breaker_threshold`, `breaker_reset` | redis, upstash | 5, 30s | circuit breaker (below) |

Any other keyword is passed to redis-py's `from_url` / Upstash's client.

#### Cache features (every cache backend)

```python
await cache.set_json("user:1", {"name": "A"}, ttl_seconds=60)   # JSON in, JSON out
user = await cache.get_json("user:1")

# Cache-aside with stampede protection: when a hot key is missing, ONE caller
# runs the loader (in this process and across processes); the rest wait for it.
user = await cache.get_or_set("user:1", load_user, ttl_seconds=60, json=True)

# A lock shared by every process using this cache; frees itself if the holder dies.
async with cache.lock("nightly-job", ttl_seconds=60):
    ...
```

Values stay plain strings unless you use the `_json` methods or `json=True`.
`get_or_set` runs the loader anyway if the lock can't be had within `lock_wait`
seconds, so a stuck lock never takes your app down.

#### Sharing one Redis between projects

```python
cache = get_cache("redis", url=REDIS_URL, prefix="myapp:")
await cache.set("user:1", "A")        # stored in Redis as "myapp:user:1"
```

Works with every cache backend and covers every key, including the ones behind
`get_or_set` and `lock()`. The prefix is used exactly as given, so include the
separator. Different prefixes on the same URL are different clients.

#### Dropped connections, timeouts and outages

| | Redis | Upstash |
|---|---|---|
| Lost connection | redis-py retries 3× with backoff; idle connections are health-checked every 30s | each request retried 3× (0.5s apart) |
| Hung command | `socket_timeout=10` | `operation_timeout=10` (Upstash's own client has none) |
| Another event loop (Celery, `asyncio.run`) | client rebuilt automatically | client rebuilt automatically |

A retried write can run twice if the connection drops after the server applied
it (`incr`, `rpush`). Redis: pass `retry=None` to switch retries off.

**Circuit breaker** (cache and Postgres). After 5 connection failures in a row
calls fail at once with `StorageUnavailableError` (a `StorageConnectionError`)
for 30 seconds, then one trial call checks whether the backend is back. This
stops a dead backend from stalling every request through its retries.
Tune with `breaker_threshold=` / `breaker_reset=`; `breaker_threshold=0` turns it off.
Errors the server itself returned (bad SQL, wrong key type) never trip it.

### Testing your own code

```python
from storage_verse_avneesh import override
from app.storage_configs import cache, db          # the same objects your code uses

async def test_endpoint():
    with override(cache):                          # fresh in-memory cache, no Redis needed
        ...
    with override(db, FakeDatabase()):             # any object with the same methods
        ...
```

Outside the block, `cache` and `db` are exactly as they were. `get_cache("memory")`
gives the same in-memory backend directly.

The library ships pytest fixtures (loaded automatically once it is installed):

```python
def test_endpoint(storage_memory_caches):       # every cache your app created -> in-memory
    ...

def test_with_a_fake_db(storage_override):      # swap any client; undone when the test ends
    storage_override(db, FakeDatabase())
```

Import your `storage_configs` first (e.g. at the top of your conftest) so the
clients exist when `storage_memory_caches` runs.

### Databases (PostgreSQL)

**Configuration** — pass it as arguments, from environment variables, or mix
the two (each field you don't pass falls back to its variable):

```python
db = get_database("postgres", dsn="postgresql://user:pw@host/dbname")
db = get_database("postgres", host="db.internal", user="app", password=PW, database="shop")
db = get_database("postgres")   # all from env: ENVIRONMENT=local_environment + DATABASE_URL,
                                #   or DB_HOST / DB_PORT / DB_USER / DB_PASSWORD / DB_NAME
```

| Argument | Default | Notes |
|---|---|---|
| `dsn` | — | full URL; can't be combined with `host`/`user`/… |
| `host`, `port`, `user`, `password`, `database` | `DB_*` env vars (`port` → 5432) | |
| `ssl` | none (`"require"` for `DATABASE_URL`) | e.g. `"require"` or an `ssl.SSLContext` |
| `min_size`, `max_size` | 2, 20 | pool size |
| `breaker_threshold`, `breaker_reset` | 5, 30s | circuit breaker (see above) |
| `statement_cache_size` | 1000 | set `0` behind a PgBouncer that lacks prepared-statement support (Neon's pooler works with the default) |
| `connect_timeout` | 10s | per connection attempt |
| `command_timeout` | none | default per query; override with `timeout=` per call |

**Two users on the same database** (say an admin and a normal app user) —
each distinct set of arguments is its own client with its own pool; `alias`
names them:

```python
admin = get_database("postgres", user="admin", password=ADMIN_PW, alias="admin", max_size=3)
app   = get_database("postgres", user="app",   password=APP_PW,   alias="app",   max_size=20)
```

Size the pools so `workers × (admin.max_size + app.max_size)` stays under
the server's `max_connections`.

**Neon** is a provider on top of the same engine: `get_database("neon")` reads
`NEON_DATABASE_URL` (then `DATABASE_URL`), requires TLS, and allows 30s to
connect so a suspended compute can wake up. It takes every setting above, so
admin + app users work the same way (`alias=`). Paste the connection string
exactly as Neon shows it; both the direct and the `-pooler` endpoint work.
Use the direct endpoint for LISTEN/NOTIFY, session-level `SET` and advisory locks.

**Queries:**

```python
row   = await db.fetchrow("SELECT * FROM users WHERE id = $1", 1)
count = await db.fetchval("SELECT count(*) FROM users")
await db.execute("UPDATE users SET last_seen = now() WHERE id = $1", 1)

async with db.transaction() as conn:   # commits on success, rolls back on error
    await conn.execute("UPDATE accounts SET balance = balance - $1 WHERE id = $2", 100, 1)
    await conn.execute("UPDATE accounts SET balance = balance + $1 WHERE id = $2", 100, 2)
```

**Reconnecting** — the pool is created on the first query and then reused;
there is no health-check query per call. If the database restarts or drops
a connection, the query that hits it rebuilds what's needed and tries once
more:

| What happened | Result |
|---|---|
| Couldn't get a connection (DB down, network blip) | pool rebuilt, retried once |
| Connection already closed when the command started | retried once |
| Connection lost *while a `SELECT`/`SHOW`/`VALUES`/`EXPLAIN` ran* | retried once (re-running can't apply anything twice) |
| Connection lost *while any other command ran* | **not** retried — it may already have been applied; raises `StorageConnectionError` |
| Inside `db.transaction()` once the block started | never retried; raises, and the transaction rolls back |
| SQL error, wrong password, query timeout | never retried |

Override the read/write guess per call with `idempotent=True` / `False`
(e.g. `await db.execute("UPDATE ... WHERE id = $1", 5, idempotent=True)`
for an update that's safe to repeat).

Errors: `StorageConnectionError` when no connection could be made or one was
lost; `StorageOperationError` for a failed query. For anything not covered
(`LISTEN`/`NOTIFY`, cursors), use `pool = await db.get_pool()` directly.

### Secrets

```python
secrets = get_secrets("env", prefix="MYAPP_")
await secrets.get("API_KEY")             # reads MYAPP_API_KEY, or None
await secrets.require("DB_PASSWORD")     # raises SecretNotFoundError if unset
```

## Good to know

- **One pool per process.** `uvicorn --workers 4` means 4 pools; size
  `max_size` so `workers × max_size` stays under the database's connection limit.
- **A retried write can run twice** in Redis and Upstash (`incr`, `rpush`) if the
  connection drops after the server applied it. Postgres is stricter: it never
  retries a write that may have been applied.
- **The circuit breaker is per process.** Each worker counts its own failures.
- **When a client is rebuilt for a new event loop** the old client's sockets are
  dropped, not closed; they are released when garbage-collected.
- **Secrets are async-only** today, and don't yet feed the database settings.

## Discovering backends

```python
import storage_verse_avneesh as sv

sv.help()                        # every callable and what it does
sv.list_backends()               # all backends, incl. ones whose extra isn't installed
sv.list_backends("cache")        # one category
sv.backend_info("upstash")       # what it needs, notes, supports_* flags
```

## Exceptions

All inherit from `StorageError`, so one `except` covers every backend:

- `BackendNotFoundError` — no backend with that name in the category.
- `BackendUnavailableError` — the backend exists but its dependency isn't installed (message has the pip command).
- `StorageConfigError` — invalid config, e.g. an alias reused with different settings.
- `StorageConnectionError` — a backend couldn't be reached.
- `StorageUnavailableError` (a `StorageConnectionError`) — failed instantly because the circuit breaker is open.
- `StorageOperationError` — an operation (get/set/fetch/…) failed.
- `StorageLockError` (a `StorageOperationError`) — `cache.lock()` couldn't get the lock within its wait time.
- `SecretNotFoundError` — `require()` found no such secret.

## Package layout

```
src/storage_verse_avneesh/
├── __init__.py          public API
├── _registry.py         the Registry every category uses
├── lifecycle.py         connect_all / health / close_all / storage_lifespan
├── _breaker.py          circuit breaker
├── help.py              help / list_backends / backend_info
├── exceptions.py
├── testing.py           override() for tests
├── pytest_plugin.py     fixtures: storage_memory_caches, storage_override
├── cache/               get_cache()      — redis/, upstash/, memory/ (+ _base, _extras, _prefix)
├── databases/           get_database()   — engines/sql/postgres/, providers/neon_db/ (more providers planned)
└── secrets/             get_secrets()    — env/
```

Adding a backend: create its folder, decorate the constructor with that
category's `@register("name")`, and add it to the `_BACKENDS` map in the
category's `__init__.py` with its pip extra.

## Development

```bash
pip install -e ".[dev]"
pytest -m "not integration"      # unit tests: no servers needed
```

**Integration tests** talk to real servers and are skipped unless you point
them at one:

| Variable | Server |
|---|---|
| `TEST_POSTGRES_DSN` | PostgreSQL where the user can `CREATE ROLE` / `CREATE SCHEMA` (e.g. a throwaway Neon branch, direct endpoint) |
| `TEST_REDIS_URL` | a Redis server |
| `TEST_UPSTASH_URL`, `TEST_UPSTASH_TOKEN` | an Upstash database |
| `TEST_NEON_URL` | a Neon database (the connection string as Neon shows it) |

```bash
pytest -m integration
```

Set `REQUIRE_INTEGRATION=1` (CI does) to make a missing Postgres/Redis server
fail instead of skip. The tests create uniquely named schemas, roles and
`sv-test:` keys and remove them afterwards — still, use throwaway databases.

CI (`.github/workflows/ci.yml`) runs the unit tests on Python 3.10–3.12 and the
Postgres and Redis integration tests against real service containers.
