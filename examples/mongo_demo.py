"""
NL2DB — MongoDB live example.

Prerequisites:
    pip install -r requirements.txt
    export ANTHROPIC_API_KEY=sk-...
    export MONGO_URI="mongodb://localhost:27017"
    export MONGO_DB="mydb"

Run:
    python examples/mongo_demo.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
from rich.console import Console

load_dotenv()

from adapters.mongo import MongoAdapter
from core.graph import run_query

console = Console()


def main() -> None:
    uri = os.getenv("MONGO_URI", "mongodb://localhost:27017")
    db_name = os.getenv("MONGO_DB")

    if not db_name:
        console.print("[red]Set MONGO_DB environment variable.[/]")
        sys.exit(1)

    if not os.getenv("ANTHROPIC_API_KEY"):
        console.print("[red]Set ANTHROPIC_API_KEY environment variable.[/]")
        sys.exit(1)

    adapter = MongoAdapter(uri=uri, database=db_name)
    console.print(f"[green]Connected to MongoDB / {db_name}[/]\n")

    question = console.input("[bold blue]Your question:[/] ").strip()
    if not question:
        return

    state = run_query(
        user_query=question,
        adapter=adapter,
        max_retries=2,
    )

    status = state.get("final_status")

    if status == "success":
        console.print(f"\n[bold green]Answer:[/] {state['result_summary']}\n")
        import json
        results = state.get("results", [])
        console.print(json.dumps(results[:10], indent=2, default=str))
    else:
        console.print(f"\n[yellow]Status:[/] {status}")
        for err in state.get("error_log", []):
            console.print(f"  [{err['agent']}] {err['reason']}")


if __name__ == "__main__":
    main()
