# src/storage_verse_avneesh/_registry.py
"""
Shared Registry class used by every category (cache, databases, secrets).

Planned responsibilities (replaces _register.py, registry.py and factory.py):
- register(name): decorator a backend uses to register its constructor
- get_constructor(name): look a backend up, with an install hint if its
  optional dependency is missing
- get_instance(name, **config): one cached client per (name, config), so
  the pool is created once and reused for the life of the process
- close_all(): close every cached client in this category
"""
