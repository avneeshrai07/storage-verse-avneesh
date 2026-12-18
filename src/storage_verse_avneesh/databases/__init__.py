# src/storage_verse_avneesh/databases/__init__.py
"""
Databases category - single entry point: get_database(name, **config).

    db = get_database("postgres")

Loads the database backends (postgres, ...) with guarded imports so a
missing optional dependency doesn't break `import storage_verse_avneesh`.
"""
