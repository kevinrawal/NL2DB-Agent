"""
NL2DB — Adapter registry.

Add new adapters here and they're automatically available to the graph.
"""

from adapters.base import DBAdapter
from adapters.postgres import PostgresAdapter
from adapters.mongo import MongoAdapter

_REGISTRY: dict[str, type[DBAdapter]] = {
    "postgresql": PostgresAdapter,
    "mongodb": MongoAdapter,
}


def get_adapter(db_type: str, **kwargs) -> DBAdapter:
    """
    Instantiate and return the correct adapter for the given db_type.

    For postgresql:
        get_adapter("postgresql", dsn="postgresql://...")

    For mongodb:
        get_adapter("mongodb", uri="mongodb://...", database="mydb")
    """
    cls = _REGISTRY.get(db_type.lower())
    if cls is None:
        supported = ", ".join(_REGISTRY.keys())
        raise ValueError(
            f"Unsupported db_type '{db_type}'. Supported: {supported}"
        )
    return cls(**kwargs)


def register_adapter(db_type: str, cls: type[DBAdapter]) -> None:
    """Register a custom adapter at runtime."""
    _REGISTRY[db_type.lower()] = cls
