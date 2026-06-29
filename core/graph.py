"""
NL2DB - LangGraph graph definition.
"""

from __future__ import annotations

from functools import partial
from typing import Literal

from langgraph.graph import END, START, StateGraph
from rich.console import Console

from adapters.base import DBAdapter
from agents.memory_agent import memory_agent
from agents.query_agent import query_agent
from core.state import AgentState

console = Console()

# Routing constants
MEMORY = "memory_agent"
QUERY  = "query_agent"
ORCH   = "orchestrator"
HALT   = END

MAX_RETRIES_DEFAULT = 2


# Orchestrator node

def orchestrator(state: AgentState) -> dict:
    """
    Pure routing node.  Reads state, updates retry counter if needed,
    and sets next-step signals.  Does not call any LLM or DB.
    """
    console.rule("[bold purple]Orchestrator[/]")

    schema_ready  = state.get("schema_ready", False)
    query_ok      = state.get("query_succeeded", False)
    stale         = state.get("schema_stale", False)
    retry_count   = state.get("retry_count", 0)
    max_retries   = state.get("max_retries", MAX_RETRIES_DEFAULT)
    final_status  = state.get("final_status", "")

    console.print(f"  schema_ready={schema_ready}  query_ok={query_ok}  "
                  f"stale={stale}  retry={retry_count}/{max_retries}")

    # Already resolved (success or hard error from memory agent)
    if final_status in ("success", "error"):
        console.print(f"  → terminal state: [bold]{final_status}[/]")
        return {}

    # Query failed + schema stale + retries remaining → re-trigger memory agent
    if not query_ok and stale and retry_count < max_retries:
        console.print("  → re-triggering memory agent (schema stale)")
        return {
            "retry_count": retry_count + 1,
            "schema_ready": False,   # forces memory agent route
            "schema_stale": False,
        }

    # Query failed + not stale (or retries exhausted) → give up
    if not query_ok and schema_ready and retry_count >= max_retries:
        console.print("  → max retries reached, halting")
        return {"final_status": "no_results"}

    if not query_ok and schema_ready:
        # Query ran but came back empty / failed without staleness
        console.print("  -> query failed without stale schema, halting")
        return {"final_status": "no_results"}

    # Default: no action needed (routing handled by conditional edges)
    return {}


# Conditional edge functions

def route_from_orchestrator(
    state: AgentState,
) -> Literal["memory_agent", "query_agent", "__end__"]:
    """Decides where to go after the orchestrator node."""

    final_status = state.get("final_status", "")
    if final_status in ("success", "error", "no_results"):
        return HALT

    if not state.get("schema_ready", False):
        return MEMORY

    return QUERY


# Graph builder

def build_graph(adapter: DBAdapter, max_retries: int = MAX_RETRIES_DEFAULT) -> StateGraph:
    """
    Build and compile the NL2DB LangGraph.

    The adapter is injected via functools.partial so nodes remain
    pure functions that accept only `state`.
    """

    bound_memory = partial(memory_agent, adapter=adapter)
    bound_query  = partial(query_agent,  adapter=adapter)

    builder = StateGraph(AgentState)

    # Nodes
    builder.add_node(ORCH,   orchestrator)
    builder.add_node(MEMORY, bound_memory)
    builder.add_node(QUERY,  bound_query)

    # Entry point
    builder.add_edge(START, ORCH)

    # Orchestrator -> (memory | query | END)
    builder.add_conditional_edges(
        ORCH,
        route_from_orchestrator,
        {MEMORY: MEMORY, QUERY: QUERY, HALT: HALT},
    )

    # Agents always return to orchestrator
    builder.add_edge(MEMORY, ORCH)
    builder.add_edge(QUERY,  ORCH)

    return builder.compile()


# Public run helper

def run_query(
    user_query: str,
    adapter: DBAdapter,
    max_retries: int = MAX_RETRIES_DEFAULT,
    connection_id: str = "default",
) -> AgentState:
    """
    High-level entry point.  Call this from your application code.

    Returns the final AgentState — inspect .result_summary for the answer
    and .results for the raw rows.
    """
    graph = build_graph(adapter, max_retries=max_retries)

    initial_state: AgentState = {
        "user_query": user_query,
        "db_type": adapter.db_type,
        "connection_id": connection_id,
        # schema context — empty until memory agent fills it
        "schema_snapshot": {},
        "relationships": [],
        "schema_hash": "",
        "last_refreshed": "",
        # execution state
        "generated_query": "",
        "query_dialect": adapter.dialect,
        "results": [],
        "result_summary": "",
        # control
        "schema_ready": False,
        "query_succeeded": False,
        "schema_stale": False,
        "retry_count": 0,
        "max_retries": max_retries,
        # audit
        "query_history": [],
        "error_log": [],
        "final_status": "",
    }

    final_state: AgentState = graph.invoke(initial_state)
    return final_state
