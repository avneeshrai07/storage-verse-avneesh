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

## Install

```bash
pip install "storage-verse-avneesh[redis]"     # Redis
pip install "storage-verse-avneesh[upstash]"   # Upstash
pip install "storage-verse-avneesh[database]"  # PostgreSQL (asyncpg)
pip install "storage-verse-avneesh[all]"       # everything
```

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
db      = get_database("postgres")   # reads DATABASE_URL / DB_* env vars
```

**`app/services/user_service.py`** — no setup, no connection handling:

```python
from app.storage_configs import cache, db

async def get_user(user_id: int):
    if cached := await cache.get(f"user:{user_id}"):
        return cached
    return await db.fetchrow("SELECT * FROM users WHERE id = $1", user_id)
```

**`app/main.py`** — optional warm-up, a health endpoint, and clean shutdown:

```python
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI

load_dotenv()

import storage_verse_avneesh as sv
import app.storage_configs  # noqa: F401  -- creates the clients

@asynccontextmanager
async def lifespan(app: FastAPI):
    await sv.connect_all()   # optional: a bad URL/password fails here, at boot
    yield
    await sv.close_all()     # closes every pool in every category

app = FastAPI(lifespan=lifespan)

@app.get("/healthz")
async def healthz():
    return await sv.health()
```

## Entry points

| Call | Returns |
|---|---|
| `get_cache(name, *, alias=None, **config)` | a `CacheBackend` (get/set/delete/incr/rpush/…) |
| `get_database(name, *, alias=None, **config)` | a `SQLDatabase` (execute/fetch/fetchrow/fetchval/transaction) |
| `get_secrets(name, *, alias=None, **config)` | a `SecretsBackend` (get/require) |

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

## Backends

| Category | `name` | Install extra | Notes |
|---|---|---|---|
| cache | `redis` | `redis` | needs `url`; pub/sub and transactions |
| cache | `upstash` | `upstash` | needs `url`, `token`; REST-based, no pub/sub or transactions |
| databases | `postgres` | `database` | configured from env vars (below) |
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

### Databases (PostgreSQL)

Configured from environment variables, read the first time a pool is
created: `ENVIRONMENT=local_environment` + `DATABASE_URL`, or
`DB_HOST` / `DB_PORT` / `DB_USER` / `DB_PASSWORD` / `DB_NAME`.

```python
row   = await db.fetchrow("SELECT * FROM users WHERE id = $1", 1)
count = await db.fetchval("SELECT count(*) FROM users")
await db.execute("UPDATE users SET last_seen = now() WHERE id = $1", 1)

async with db.transaction() as conn:   # commits on success, rolls back on error
    await conn.execute("UPDATE accounts SET balance = balance - $1 WHERE id = $2", 100, 1)
    await conn.execute("UPDATE accounts SET balance = balance + $1 WHERE id = $2", 100, 2)
```

Query failures raise `StorageOperationError`. For anything not covered
(`LISTEN`/`NOTIFY`, cursors), use `pool = await db.get_pool()` directly.

### Secrets

```python
secrets = get_secrets("env", prefix="MYAPP_")
await secrets.get("API_KEY")             # reads MYAPP_API_KEY, or None
await secrets.require("DB_PASSWORD")     # raises SecretNotFoundError if unset
```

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
- `StorageOperationError` — an operation (get/set/fetch/…) failed.
- `SecretNotFoundError` — `require()` found no such secret.

## Package layout

```
src/storage_verse_avneesh/
├── __init__.py          public API
├── _registry.py         the Registry every category uses
├── lifecycle.py         connect_all / health / close_all
├── help.py              help / list_backends / backend_info
├── exceptions.py
├── cache/               get_cache()      — redis/, upstash/
├── databases/           get_database()   — engines/sql/postgres/, providers/ (planned)
└── secrets/             get_secrets()    — env/
```

Adding a backend: create its folder, decorate the constructor with that
category's `@register("name")`, and add it to the `_BACKENDS` map in the
category's `__init__.py` with its pip extra.

## Development

```bash
pip install -e ".[dev]"
pytest
```
