"""
NL2DB - PostgreSQL adapter.

Uses psycopg2.  Pass a DSN string like:
  postgresql://user:pass@host:5432/dbname
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import psycopg2
import psycopg2.extras

from adapters.base import DBAdapter
from core.state import Relationship, TableSchema


class PostgresAdapter(DBAdapter):

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._conn: psycopg2.extensions.connection | None = None

    # Connection

    def _get_conn(self) -> psycopg2.extensions.connection:
        if self._conn is None or self._conn.closed:
            self._conn = psycopg2.connect(self._dsn)
        return self._conn

    def _cursor(self) -> psycopg2.extras.RealDictCursor:
        return self._get_conn().cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    # Identity

    @property
    def db_type(self) -> str:
        return "postgresql"

    @property
    def dialect(self) -> str:
        return "sql"

    # Introspection

    def introspect(self) -> dict[str, TableSchema]:
        cur = self._cursor()

        # Columns + types
        cur.execute(
            """
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
            ORDER BY table_name, ordinal_position
            """
        )
        rows = cur.fetchall()

        schema: dict[str, dict] = {}
        for row in rows:
            tbl = row["table_name"]
            if tbl not in schema:
                schema[tbl] = {"columns": {}, "primary_keys": [], "indexes": [], "approx_row_count": 0}
            schema[tbl]["columns"][row["column_name"]] = row["data_type"]

        # Primary keys
        cur.execute(
            """
            SELECT kcu.table_name, kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name
             AND tc.table_schema    = kcu.table_schema
            WHERE tc.constraint_type = 'PRIMARY KEY'
              AND tc.table_schema    = 'public'
            """
        )
        for row in cur.fetchall():
            tbl = row["table_name"]
            if tbl in schema:
                schema[tbl]["primary_keys"].append(row["column_name"])

        # Approx row counts (fast — no full table scan)
        cur.execute(
            """
            SELECT relname AS table_name,
                   reltuples::bigint AS approx_count
            FROM pg_class
            WHERE relkind = 'r'
              AND relnamespace = (
                    SELECT oid FROM pg_namespace WHERE nspname = 'public'
              )
            """
        )
        for row in cur.fetchall():
            tbl = row["table_name"]
            if tbl in schema:
                schema[tbl]["approx_row_count"] = max(0, row["approx_count"])

        return schema  # type: ignore[return-value]

    def get_relationships(self) -> list[Relationship]:
        cur = self._cursor()
        cur.execute(
            """
            SELECT
                kcu.table_name  AS from_table,
                kcu.column_name AS from_col,
                ccu.table_name  AS to_table,
                ccu.column_name AS to_col
            FROM information_schema.table_constraints AS tc
            JOIN information_schema.key_column_usage AS kcu
              ON tc.constraint_name = kcu.constraint_name
             AND tc.table_schema    = kcu.table_schema
            JOIN information_schema.constraint_column_usage AS ccu
              ON ccu.constraint_name = tc.constraint_name
             AND ccu.table_schema    = tc.table_schema
            WHERE tc.constraint_type = 'FOREIGN KEY'
              AND tc.table_schema    = 'public'
            """
        )
        return [
            Relationship(
                from_table=r["from_table"],
                from_col=r["from_col"],
                to_table=r["to_table"],
                to_col=r["to_col"],
            )
            for r in cur.fetchall()
        ]

    def schema_hash(self) -> str:
        """Hash the column list from information_schema — changes when schema changes."""
        cur = self._cursor()
        cur.execute(
            """
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
            ORDER BY table_name, ordinal_position
            """
        )
        rows = cur.fetchall()
        fingerprint = json.dumps([dict(r) for r in rows], sort_keys=True)
        return hashlib.sha256(fingerprint.encode()).hexdigest()[:16]

    # Execution

    def execute(self, query: str) -> list[dict[str, Any]]:
        try:
            cur = self._cursor()
            cur.execute(query)
            rows = cur.fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:
            self._get_conn().rollback()
            raise RuntimeError(f"PostgreSQL execution error: {exc}") from exc
