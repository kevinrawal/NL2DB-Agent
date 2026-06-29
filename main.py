"""
NL2DB — CLI entry point.

Usage:
  python main.py --db postgresql --dsn "postgresql://user:pass@host:5432/mydb"
  python main.py --db mongodb    --uri "mongodb://localhost:27017" --mongo-db mydb

Set ANTHROPIC_API_KEY in your environment or .env file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

load_dotenv()

console = Console()


def build_adapter(args: argparse.Namespace):
    """Instantiate the right adapter based on CLI args."""
    from adapters import get_adapter

    if args.db == "postgresql":
        if not args.dsn:
            console.print("[red]--dsn required for postgresql[/]")
            sys.exit(1)
        return get_adapter("postgresql", dsn=args.dsn)

    elif args.db == "mongodb":
        if not args.uri or not args.mongo_db:
            console.print("[red]--uri and --mongo-db required for mongodb[/]")
            sys.exit(1)
        return get_adapter("mongodb", uri=args.uri, database=args.mongo_db)

    else:
        console.print(f"[red]Unknown --db value: {args.db}[/]")
        sys.exit(1)


def print_results(state) -> None:
    status = state.get("final_status", "unknown")

    if status == "success":
        console.print(
            Panel(
                state.get("result_summary", ""),
                title="[bold green]Answer[/]",
                border_style="green",
            )
        )

        results = state.get("results", [])
        if results:
            table = Table(show_header=True, header_style="bold cyan")
            cols = list(results[0].keys())
            for col in cols:
                table.add_column(col)
            for row in results[:20]:
                table.add_row(*[str(row.get(c, "")) for c in cols])
            console.print(table)
            if len(results) > 20:
                console.print(f"[dim]… and {len(results) - 20} more rows[/]")

        console.print(
            f"\n[dim]Generated query:[/]\n[italic]{state.get('generated_query', '')}[/]\n"
        )

    elif status == "no_results":
        console.print(
            Panel(
                "No results were found for your query.",
                title="[bold yellow]No Results[/]",
                border_style="yellow",
            )
        )
        errors = state.get("error_log", [])
        if errors:
            console.print("[dim]Errors encountered:[/]")
            for e in errors:
                console.print(f"  [{e['agent']}] {e['reason']}")

    else:
        console.print(
            Panel(
                "\n".join(
                    f"[{e['agent']}] {e['reason']}"
                    for e in state.get("error_log", [])
                ),
                title="[bold red]Error[/]",
                border_style="red",
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="NL2DB — Natural language DB queries")
    parser.add_argument("--db", required=True, choices=["postgresql", "mongodb"], help="Database type")
    parser.add_argument("--dsn", help="PostgreSQL DSN (postgresql://user:pass@host/db)")
    parser.add_argument("--uri", help="MongoDB URI (mongodb://...)")
    parser.add_argument("--mongo-db", dest="mongo_db", help="MongoDB database name")
    parser.add_argument("--max-retries", type=int, default=2, help="Max schema refresh retries")
    parser.add_argument("--query", help="Run a single query and exit (non-interactive)")
    args = parser.parse_args()

    if not os.getenv("ANTHROPIC_API_KEY"):
        console.print("[red]ANTHROPIC_API_KEY not set. Add it to .env or export it.[/]")
        sys.exit(1)

    adapter = build_adapter(args)

    console.print(
        Panel(
            f"[bold]NL2DB[/] — connected to [cyan]{adapter.db_type}[/]\n"
            "Type your question in plain English. Type [bold]exit[/] to quit.",
            title="Natural Language DB Query Engine",
            border_style="blue",
        )
    )

    from core.graph import run_query

    # Single-shot mode
    if args.query:
        state = run_query(
            user_query=args.query,
            adapter=adapter,
            max_retries=args.max_retries,
        )
        print_results(state)
        return

    # Interactive REPL
    while True:
        try:
            user_input = console.input("\n[bold blue]You:[/] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\nBye!")
            break

        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit", "q"):
            console.print("Bye!")
            break

        state = run_query(
            user_query=user_input,
            adapter=adapter,
            max_retries=args.max_retries,
        )
        print_results(state)


if __name__ == "__main__":
    main()
