"""
NL2DB - Memory agent node.

Responsibilities:
  1. Connect to the DB via the adapter
  2. Introspect schema (tables/collections, columns, types, row counts, FKs)
  3. Compute schema_hash for staleness detection
  4. Write everything into state
  5. Set schema_ready = True so the orchestrator routes to the query agent
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from rich.console import Console

from adapters.base import DBAdapter
from core.state import AgentState, ErrorRecord

console = Console()


def memory_agent(state: AgentState, adapter: DBAdapter) -> dict:
    """
    LangGraph node — memory agent.

    Returns a partial state update dict.
    """
    console.rule("[bold teal]Memory Agent[/]")
    console.print(f"  DB type  : [cyan]{adapter.db_type}[/]")
    console.print(f"  Dialect  : [cyan]{adapter.dialect}[/]")
    console.print(f"  Retry #  : [yellow]{state.get('retry_count', 0)}[/]")

    try:
        # --- 1. Schema introspection -----------------------------------------
        console.print("  [dim]Introspecting schema…[/]")
        snapshot = adapter.introspect()
        console.print(f"  [green]Found {len(snapshot)} tables/collections[/]")

        # --- 2. Relationships -------------------------------------------------
        relationships = adapter.get_relationships()
        console.print(f"  [green]Found {len(relationships)} relationships[/]")

        # --- 3. Schema hash for staleness tracking ---------------------------
        live_hash = adapter.schema_hash()
        console.print(f"  [dim]Schema hash: {live_hash}[/]")

        # --- 4. Connection fingerprint (never store raw credentials) ---------
        conn_id = hashlib.sha256(
            f"{adapter.db_type}:{state.get('connection_id', 'default')}".encode()
        ).hexdigest()[:12]

        now = datetime.now(timezone.utc).isoformat()

        console.print("  [bold green]✓ Schema loaded, signalling query agent[/]")

        return {
            "schema_snapshot": snapshot,
            "relationships": relationships,
            "schema_hash": live_hash,
            "last_refreshed": now,
            "connection_id": conn_id,
            "schema_ready": True,
            "schema_stale": False,          # freshly loaded — not stale
            "db_type": adapter.db_type,
            "query_dialect": adapter.dialect,
        }

    except Exception as exc:
        error_msg = str(exc)
        console.print(f"  [bold red]✗ Memory agent error: {error_msg}[/]")

        existing_errors: list[ErrorRecord] = list(state.get("error_log", []))
        existing_errors.append(
            ErrorRecord(
                agent="memory_agent",
                reason=error_msg,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
        )

        return {
            "schema_ready": False,
            "error_log": existing_errors,
            "final_status": "error",
        }
