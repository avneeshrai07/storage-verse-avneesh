# src/storage_verse_avneesh/databases/engines/__init__.py
"""
Database engines - one folder per database program + driver, grouped by type.

- sql/     relational: postgres, mysql
- nosql/   non-relational: mongodb

An engine owns the connection pool, automatic reconnect, and the query
methods. Hosting providers (../providers/) are connection profiles on top
of an engine: they adjust SSL, timeouts and auth, but reuse the engine.
"""
