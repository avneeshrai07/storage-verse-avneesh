# src/storage_verse_avneesh/secrets/protocols.py
"""
SecretsBackend protocol - the interface every secrets backend implements.

Planned methods:
- get(name, default=None) -> value or default
- require(name) -> value, raises SecretNotFoundError if missing
- close()
"""
