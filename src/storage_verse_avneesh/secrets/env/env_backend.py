# src/storage_verse_avneesh/secrets/env/env_backend.py
"""
"env" secrets backend - reads secrets from environment variables.

No extra dependencies. Optional prefix, e.g. get_secrets("env", prefix="MYAPP_")
makes get("DB_PASSWORD") read MYAPP_DB_PASSWORD.
"""
