# src/storage_verse_avneesh/secrets/__init__.py
"""
Secrets category - single entry point: get_secrets(name, **config).

    secrets = get_secrets("env")

Loads the secrets backends (env, ...) with guarded imports so a missing
optional dependency doesn't break `import storage_verse_avneesh`.
"""
