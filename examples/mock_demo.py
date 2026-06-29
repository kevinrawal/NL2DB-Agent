"""
NL2DB — Example / quick test using a MockAdapter.

Run this WITHOUT needing a real database to verify the agent graph works:

    ANTHROPIC_API_KEY=sk-... python examples/mock_demo.py

The MockAdapter returns a hardcoded schema and fake rows so you can
exercise all three agents and the routing logic locally.
"""

from __future__ import annotations

import hashlib
import sys
import os

# Allow running from project root
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel

load_dotenv()

from adapters.base import DBAdapter
from core.graph import run_query
from core.state import Relationship, TableSchema

console = Console()

# ── Mock adapter ──────────────────────────────────────────────────────────────

MOCK_SCHEMA: dict[str, TableSchema] = {
    "users": TableSchema(
        columns={
            "id": "integer",
            "name": "varchar",
            "email": "varchar",
            "created_at": "timestamp",
        },
        primary_keys=["id"],
        indexes=["email"],
        approx_row_count=12_500,
    ),
    "orders": TableSchema(
        columns={
            "id": "integer",
            "user_id": "integer",
            "total": "numeric",
            "status": "varchar",
            "created_at": "timestamp",
        },
        primary_keys=["id"],
        indexes=["user_id", "status"],
        approx_row_count=48_000,
    ),
    "products": TableSchema(
        columns={
            "id": "integer",
            "name": "varchar",
            "price": "numeric",
            "category": "varchar",
            "stock": "integer",
        },
        primary_keys=["id"],
        indexes=["category"],
        approx_row_count=1_200,
    ),
}

MOCK_RELATIONSHIPS: list[Relationship] = [
    Relationship(
        from_table="orders",
        from_col="user_id",
        to_table="users",
        to_col="id",
    )
]

MOCK_ROWS = [
    {"id": 1, "name": "Alice Patel",   "email": "alice@example.com", "created_at": "2024-01-15"},
    {"id": 2, "name": "Bob Chen",      "email": "bob@example.com",   "created_at": "2024-02-20"},
    {"id": 3, "name": "Carol Nguyen",  "email": "carol@example.com", "created_at": "2024-03-10"},
]


class MockAdapter(DBAdapter):
    """In-memory adapter for local testing — no real DB needed."""

    @property
    def db_type(self) -> str:
        return "postgresql"

    @property
    def dialect(self) -> str:
        return "sql"

    def introspect(self) -> dict[str, TableSchema]:
        return MOCK_SCHEMA

    def get_relationships(self) -> list[Relationship]:
        return MOCK_RELATIONSHIPS

    def schema_hash(self) -> str:
        fingerprint = str(sorted(MOCK_SCHEMA.keys()))
        return hashlib.sha256(fingerprint.encode()).hexdigest()[:16]

    def execute(self, query: str):
        console.print(f"\n  [dim][MockAdapter] Would execute:\n  {query}[/]")
        return MOCK_ROWS


# ── Demo run ──────────────────────────────────────────────────────────────────

def demo() -> None:
    if not os.getenv("ANTHROPIC_API_KEY"):
        console.print("[red]Set ANTHROPIC_API_KEY first.[/]")
        sys.exit(1)

    adapter = MockAdapter()

    queries = [
        "Show me all users who signed up in 2024",
        "How many orders are in each status?",
        "Which products have less than 10 items in stock?",
    ]

    for q in queries:
        console.print(Panel(f"[bold]{q}[/]", title="User Query", border_style="blue"))

        state = run_query(
            user_query=q,
            adapter=adapter,
            max_retries=2,
        )

        status = state.get("final_status", "?")
        summary = state.get("result_summary", "")
        query_used = state.get("generated_query", "")

        console.print(f"\n  [bold green]Status:[/]  {status}")
        console.print(f"  [bold green]Summary:[/] {summary}")
        console.print(f"  [dim]Query:   {query_used}[/]")
        console.print()


if __name__ == "__main__":
    demo()
