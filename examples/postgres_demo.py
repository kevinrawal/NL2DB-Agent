"""
NL2DB — PostgreSQL live example.

Prerequisites:
    pip install -r requirements.txt
    export ANTHROPIC_API_KEY=sk-...
    export PG_DSN="postgresql://user:password@localhost:5432/mydb"

Run:
    python examples/postgres_demo.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

load_dotenv()

from adapters.postgres import PostgresAdapter
from core.graph import run_query

console = Console()


def main() -> None:
    dsn = os.getenv("PG_DSN")
    if not dsn:
        console.print("[red]Set PG_DSN environment variable.[/]")
        sys.exit(1)

    if not os.getenv("ANTHROPIC_API_KEY"):
        console.print("[red]Set ANTHROPIC_API_KEY environment variable.[/]")
        sys.exit(1)

    adapter = PostgresAdapter(dsn=dsn)
    console.print("[green]Connected to PostgreSQL[/]\n")

    question = console.input("[bold blue]Your question:[/] ").strip()
    if not question:
        console.print("[yellow]No question entered.[/]")
        return

    state = run_query(
        user_query=question,
        adapter=adapter,
        max_retries=2,
    )

    status = state.get("final_status")

    if status == "success":
        console.print(f"\n[bold green]Answer:[/] {state['result_summary']}\n")
        results = state.get("results", [])
        if results:
            t = Table(show_header=True, header_style="bold cyan")
            for col in results[0].keys():
                t.add_column(col)
            for row in results[:30]:
                t.add_row(*[str(v) for v in row.values()])
            console.print(t)
    else:
        console.print(f"\n[yellow]Status:[/] {status}")
        for err in state.get("error_log", []):
            console.print(f"  [{err['agent']}] {err['reason']}")


if __name__ == "__main__":
    main()
