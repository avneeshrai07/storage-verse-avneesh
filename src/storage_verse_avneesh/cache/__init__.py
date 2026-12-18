# src/storage_verse_avneesh/cache/__init__.py
"""
Cache category - single entry point: get_cache(name, **config).

    cache = get_cache("redis", url=REDIS_URL)
    cache = get_cache("upstash", url=UPSTASH_URL, token=UPSTASH_TOKEN)

Loads the cache backends (redis, upstash, ...) with guarded imports so a
missing optional dependency doesn't break `import storage_verse_avneesh`.
"""
