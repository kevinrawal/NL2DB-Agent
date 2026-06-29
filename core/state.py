"""
NL2DB - Shared graph state.

This TypedDict is the single communication channel between all agents.
LangGraph passes it by value to every node; nodes return partial updates.
"""

from __future__ import annotations

from typing import Any, Optional
from typing_extensions import TypedDict


class TableSchema(TypedDict):
    columns: dict[str, str]          # column_name -> type string
    primary_keys: list[str]
    indexes: list[str]
    approx_row_count: int


class Relationship(TypedDict):
    from_table: str
    from_col: str
    to_table: str
    to_col: str


class QueryRecord(TypedDict):
    natural_language: str
    generated_query: str
    dialect: str
    succeeded: bool
    error: Optional[str]


class ErrorRecord(TypedDict):
    agent: str
    reason: str
    timestamp: str


class AgentState(TypedDict):
    #  User input
    user_query: str

    # DB connection (credentials never stored; caller injects adapter)
    db_type: str                        # "postgresql" | "mongodb" | "mysql"
    connection_id: str                  # opaque ref / hashed DSN

    # Schema context (written by memory agent)
    schema_snapshot: dict[str, TableSchema]   # table_name -> TableSchema
    relationships: list[Relationship]
    schema_hash: str                    # fingerprint - staleness detection
    last_refreshed: str                 # ISO-8601 timestamp

    # Execution state
    generated_query: str
    query_dialect: str                  # "sql" | "mql"
    results: list[dict[str, Any]]
    result_summary: str                 # human-readable answer

    # Control flow flags
    schema_ready: bool
    query_succeeded: bool
    schema_stale: bool                  # live hash != stored hash
    retry_count: int
    max_retries: int

    # Audit
    query_history: list[QueryRecord]
    error_log: list[ErrorRecord]
    final_status: str                   # "success" | "no_results" | "error"
