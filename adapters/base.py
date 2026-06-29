"""
NL2DB - Abstract DBAdapter interface.

Every concrete adapter (Postgres, Mongo, MySQL…) implements this protocol.
Agents never import a driver directly — they call adapter methods only.
This is the DB-agnosticism boundary.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from core.state import TableSchema, Relationship


class DBAdapter(ABC):
    """
    Pluggable database adapter.  Swap this to support any database without
    touching agent logic.
    """

    # Identity

    @property
    @abstractmethod
    def db_type(self) -> str:
        """Return a short identifier: 'postgresql', 'mongodb', 'mysql' …"""

    @property
    @abstractmethod
    def dialect(self) -> str:
        """Return query dialect: 'sql' or 'mql' (Mongo Query Language)."""

    # Introspection (called by memory agent)

    @abstractmethod
    def introspect(self) -> dict[str, TableSchema]:
        """
        Return a schema snapshot: {table_name: TableSchema}.
        For relational DBs this queries information_schema.
        For Mongo this samples collections.
        """

    @abstractmethod
    def get_relationships(self) -> list[Relationship]:
        """
        Return foreign-key / reference relationships.
        Returns an empty list for DBs without enforced FK constraints.
        """

    @abstractmethod
    def schema_hash(self) -> str:
        """
        Return a lightweight fingerprint of the live schema.
        Memory agent stores this; query agent recomputes it to detect staleness.
        """

    # Execution (called by query agent)

    @abstractmethod
    def execute(self, query: str) -> list[dict[str, Any]]:
        """
        Execute a query string and return results normalised to a list of dicts.
        Raises RuntimeError on execution failure (caught by query agent).
        """

    # Helpers

    def schema_to_prompt_text(self, snapshot: dict[str, TableSchema]) -> str:
        """
        Render the schema snapshot as a compact text block suitable for
        injection into an LLM prompt.  Adapters can override for DB-specific
        formatting (e.g. Mongo shows sample documents instead of column types).
        """
        lines: list[str] = []
        for table, meta in snapshot.items():
            col_parts = ", ".join(
                f"{col} ({typ})" for col, typ in meta["columns"].items()
            )
            pk_note = ""
            if meta["primary_keys"]:
                pk_note = f"  PK: {', '.join(meta['primary_keys'])}"
            lines.append(
                f"Table: {table}\n"
                f"  Columns: {col_parts}\n"
                f"  Rows (approx): {meta['approx_row_count']}"
                + (f"\n{pk_note}" if pk_note else "")
            )
        return "\n\n".join(lines)
