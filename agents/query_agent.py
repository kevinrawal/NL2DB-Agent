"""
NL2DB — Query agent node.

Responsibilities:
  1. Read schema context from state
  2. Call Claude to generate a DB-appropriate query (SQL or MQL JSON)
  3. Execute it via the adapter
  4. On failure: check if the schema has gone stale (hash mismatch)
  5. Return results or signal retry/failure to the orchestrator
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import anthropic
from rich.console import Console

from adapters.base import DBAdapter
from core.state import AgentState, ErrorRecord, QueryRecord

console = Console()

_client = anthropic.Anthropic()
_MODEL = "claude-sonnet-4-6"


# - Prompt builders

def _build_sql_prompt(state: AgentState, adapter: DBAdapter) -> str:
    schema_text = adapter.schema_to_prompt_text(state["schema_snapshot"])
    relationships = state.get("relationships", [])
    rel_text = ""
    if relationships:
        rel_lines = [
            f"  {r['from_table']}.{r['from_col']} → {r['to_table']}.{r['to_col']}"
            for r in relationships
        ]
        rel_text = "\nRelationships (FK):\n" + "\n".join(rel_lines)

    return f"""You are an expert SQL query writer for {state['db_type']}.

Database schema:
{schema_text}
{rel_text}

User question: {state['user_query']}

Rules:
- Write a single, valid SQL SELECT statement only.
- Use table/column names exactly as shown in the schema.
- Add a LIMIT 100 unless the user asks for counts or aggregates.
- Do NOT include any explanation or markdown — return only the raw SQL.
"""


def _build_mql_prompt(state: AgentState, adapter: DBAdapter) -> str:
    schema_text = adapter.schema_to_prompt_text(state["schema_snapshot"])

    return f"""You are an expert MongoDB query writer.

Database schema (inferred from document samples):
{schema_text}

User question: {state['user_query']}

Rules:
- Return a single valid JSON object (not an array, not markdown).
- The JSON must have these fields:
    "collection": <string>       — the collection to query
    "operation":  "find" | "aggregate" | "count"
    "filter":     {{}}             — for find/count
    "projection": {{}}             — optional, for find
    "pipeline":   []             — for aggregate
    "limit":      100            — default, adjust if user asks for counts
- Do NOT include any explanation — return only the raw JSON.
"""


# ── LLM call ─────────────────────────────────────────────────────────────────

def _generate_query(state: AgentState, adapter: DBAdapter) -> str:
    if state["query_dialect"] == "sql":
        prompt = _build_sql_prompt(state, adapter)
    else:
        prompt = _build_mql_prompt(state, adapter)

    console.print("  [dim]Calling Claude to generate query…[/]")

    message = _client.messages.create(
        model=_MODEL,
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )

    raw = message.content[0].text.strip()

    # Strip markdown code fences if Claude added them
    raw = re.sub(r"^```[a-z]*\n?", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\n?```$", "", raw, flags=re.IGNORECASE)

    return raw.strip()


def _build_summary_prompt(query: str, results: list[dict], user_query: str) -> str:
    results_preview = json.dumps(results[:10], indent=2, default=str)
    return f"""You are a data analyst summarising database query results for a business user.

User question: {user_query}

Query executed:
{query}

Results (first {min(len(results), 10)} of {len(results)} rows):
{results_preview}

Write a concise, plain-English summary of the results that directly answers the user's question.
Include key numbers, totals, or notable patterns.  2-4 sentences max.
"""


def _generate_summary(query: str, results: list[dict], user_query: str) -> str:
    if not results:
        return "The query returned no results."

    message = _client.messages.create(
        model=_MODEL,
        max_tokens=256,
        messages=[
            {
                "role": "user",
                "content": _build_summary_prompt(query, results, user_query),
            }
        ],
    )
    return message.content[0].text.strip()


# ── Main node ─────────────────────────────────────────────────────────────────

def query_agent(state: AgentState, adapter: DBAdapter) -> dict:
    """
    LangGraph node — query agent.

    Returns a partial state update dict.
    """
    console.rule("[bold coral]Query Agent[/]")
    console.print(f"  Dialect  : [cyan]{state.get('query_dialect', '?')}[/]")
    console.print(f"  Query    : [italic]{state['user_query'][:80]}[/]")

    existing_errors: list[ErrorRecord] = list(state.get("error_log", []))
    history: list[QueryRecord] = list(state.get("query_history", []))

    try:
        # --- 1. Generate query -----------------------------------------------
        generated = _generate_query(state, adapter)
        console.print(f"\n  [bold]Generated query:[/]\n  [dim]{generated[:300]}[/]\n")

        # --- 2. Execute query ------------------------------------------------
        console.print("  [dim]Executing query…[/]")
        results = adapter.execute(generated)
        console.print(f"  [green]✓ {len(results)} rows returned[/]")

        # --- 3. Summarise results for the user --------------------------------
        summary = _generate_summary(generated, results, state["user_query"])

        history.append(
            QueryRecord(
                natural_language=state["user_query"],
                generated_query=generated,
                dialect=state["query_dialect"],
                succeeded=True,
                error=None,
            )
        )

        return {
            "generated_query": generated,
            "results": results,
            "result_summary": summary,
            "query_succeeded": True,
            "schema_stale": False,
            "query_history": history,
            "final_status": "success",
        }

    except Exception as exc:
        error_msg = str(exc)
        console.print(f"  [bold red]✗ Query failed: {error_msg}[/]")

        # --- 4. Staleness detection ------------------------------------------
        stale = False
        try:
            live_hash = adapter.schema_hash()
            stored_hash = state.get("schema_hash", "")
            if live_hash != stored_hash:
                stale = True
                console.print(
                    f"  [bold yellow]⚠ Schema changed (stored={stored_hash}, live={live_hash})[/]"
                )
        except Exception:
            pass  # Can't reach DB — not a staleness issue

        history.append(
            QueryRecord(
                natural_language=state["user_query"],
                generated_query=state.get("generated_query", ""),
                dialect=state["query_dialect"],
                succeeded=False,
                error=error_msg,
            )
        )

        existing_errors.append(
            ErrorRecord(
                agent="query_agent",
                reason=error_msg,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
        )

        return {
            "query_succeeded": False,
            "schema_stale": stale,
            "query_history": history,
            "error_log": existing_errors,
            "results": [],
        }
