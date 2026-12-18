# src/storage_verse_avneesh/databases/engines/sql/__init__.py
"""
SQL engines - relational databases queried with SQL.

- postgres/   PostgreSQL via asyncpg
- mysql/      MySQL via aiomysql/asyncmy (planned)

Both expose the same methods (execute, fetch, fetchrow, fetchval,
transaction); only the placeholder style differs ($1 vs %s).
"""
