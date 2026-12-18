# src/storage_verse_avneesh/databases/providers/__init__.py
"""
Database providers - where a database is hosted.

A provider is a connection profile on top of an engine (see ../engines/):
it adjusts settings such as SSL, statement cache, timeouts and auth, but
reuses the engine's pool and query methods.

- aws_rds/         AWS RDS (postgres or mysql engine)
- neon_db/         Neon (postgres engine)
- supabase/        Supabase (postgres engine)
- mongodb_atlas/   MongoDB Atlas (mongodb engine)
"""
