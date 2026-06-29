"""
NL2DB — Unit tests for graph routing and agent logic.

These tests use a MockAdapter so no real DB or API key is needed for
routing/state tests.  Tests that call Claude are marked with @pytest.mark.llm
and skipped unless ANTHROPIC_API_KEY is set.
"""

from __future__ import annotations

import hashlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from adapters.base import DBAdapter
from core.graph import (
    HALT,
    MEMORY,
    ORCH,
    QUERY,
    orchestrator,
    route_from_orchestrator,
)
from core.state import AgentState, Relationship, TableSchema


# ── Shared fixtures ───────────────────────────────────────────────────────────

MOCK_SCHEMA: dict[str, TableSchema] = {
    "users": TableSchema(
        columns={"id": "integer", "name": "varchar"},
        primary_keys=["id"],
        indexes=[],
        approx_row_count=100,
    )
}


def _base_state(**overrides) -> AgentState:
    state: AgentState = {
        "user_query": "show all users",
        "db_type": "postgresql",
        "connection_id": "test",
        "schema_snapshot": {},
        "relationships": [],
        "schema_hash": "",
        "last_refreshed": "",
        "generated_query": "",
        "query_dialect": "sql",
        "results": [],
        "result_summary": "",
        "schema_ready": False,
        "query_succeeded": False,
        "schema_stale": False,
        "retry_count": 0,
        "max_retries": 2,
        "query_history": [],
        "error_log": [],
        "final_status": "",
    }
    state.update(overrides)
    return state


# ── Routing tests ─────────────────────────────────────────────────────────────

class TestOrchestratorRouting:

    def test_no_schema_routes_to_memory(self):
        state = _base_state(schema_ready=False)
        assert route_from_orchestrator(state) == MEMORY

    def test_schema_ready_routes_to_query(self):
        state = _base_state(schema_ready=True)
        assert route_from_orchestrator(state) == QUERY

    def test_success_routes_to_end(self):
        state = _base_state(final_status="success")
        assert route_from_orchestrator(state) == HALT

    def test_no_results_routes_to_end(self):
        state = _base_state(final_status="no_results")
        assert route_from_orchestrator(state) == HALT

    def test_error_routes_to_end(self):
        state = _base_state(final_status="error")
        assert route_from_orchestrator(state) == HALT


class TestOrchestratorNode:

    def test_stale_schema_triggers_retry(self):
        state = _base_state(
            schema_ready=True,
            query_succeeded=False,
            schema_stale=True,
            retry_count=0,
            max_retries=2,
        )
        update = orchestrator(state)
        assert update["retry_count"] == 1
        assert update["schema_ready"] is False

    def test_max_retries_reached_halts(self):
        state = _base_state(
            schema_ready=True,
            query_succeeded=False,
            schema_stale=True,
            retry_count=2,
            max_retries=2,
        )
        update = orchestrator(state)
        assert update["final_status"] == "no_results"

    def test_query_fail_no_stale_halts(self):
        state = _base_state(
            schema_ready=True,
            query_succeeded=False,
            schema_stale=False,
            retry_count=0,
        )
        update = orchestrator(state)
        assert update["final_status"] == "no_results"

    def test_success_status_is_passthrough(self):
        state = _base_state(final_status="success")
        update = orchestrator(state)
        assert update == {}


# ── Memory agent tests ────────────────────────────────────────────────────────

class TestMemoryAgent:

    def test_memory_agent_populates_state(self):
        from agents.memory_agent import memory_agent

        class GoodAdapter(DBAdapter):
            @property
            def db_type(self): return "postgresql"
            @property
            def dialect(self): return "sql"
            def introspect(self): return MOCK_SCHEMA
            def get_relationships(self): return []
            def schema_hash(self): return "abc123"

        state = _base_state()
        update = memory_agent(state, adapter=GoodAdapter())

        assert update["schema_ready"] is True
        assert "users" in update["schema_snapshot"]
        assert update["schema_hash"] == "abc123"

    def test_memory_agent_handles_db_error(self):
        from agents.memory_agent import memory_agent

        class BrokenAdapter(DBAdapter):
            @property
            def db_type(self): return "postgresql"
            @property
            def dialect(self): return "sql"
            def introspect(self): raise ConnectionError("DB unreachable")
            def get_relationships(self): return []
            def schema_hash(self): return ""

        state = _base_state()
        update = memory_agent(state, adapter=BrokenAdapter())

        assert update["schema_ready"] is False
        assert update["final_status"] == "error"
        assert len(update["error_log"]) == 1


# ── Query agent unit tests (no LLM call) ──────────────────────────────────────

class TestQueryAgentStalenessDetection:

    def test_detects_stale_schema(self):
        """
        Simulate: query fails AND live hash differs from stored hash.
        query_agent should set schema_stale=True.
        """
        from agents.query_agent import query_agent

        stored_hash = "oldhash1234567"

        class StaleAdapter(DBAdapter):
            @property
            def db_type(self): return "postgresql"
            @property
            def dialect(self): return "sql"
            def introspect(self): return MOCK_SCHEMA
            def get_relationships(self): return []
            def schema_hash(self): return "newhash9999999"   # ← different
            def execute(self, query):
                raise RuntimeError("column does not exist")

        # Patch _generate_query to avoid LLM call
        import agents.query_agent as qa_module
        original = qa_module._generate_query
        qa_module._generate_query = lambda state, adapter: "SELECT * FROM users"

        try:
            state = _base_state(
                schema_ready=True,
                schema_snapshot=MOCK_SCHEMA,
                schema_hash=stored_hash,
                query_dialect="sql",
            )
            update = query_agent(state, adapter=StaleAdapter())
            assert update["query_succeeded"] is False
            assert update["schema_stale"] is True
        finally:
            qa_module._generate_query = original


# ── Integration smoke test (requires ANTHROPIC_API_KEY) ──────────────────────

@pytest.mark.skipif(
    not os.getenv("ANTHROPIC_API_KEY"),
    reason="ANTHROPIC_API_KEY not set",
)
def test_full_graph_with_mock_adapter():
    """
    End-to-end: full graph run with MockAdapter.
    Requires a real Anthropic API key.
    """
    from core.graph import run_query

    class MockAdapter(DBAdapter):
        @property
        def db_type(self): return "postgresql"
        @property
        def dialect(self): return "sql"
        def introspect(self): return MOCK_SCHEMA
        def get_relationships(self): return []
        def schema_hash(self):
            return hashlib.sha256(b"mock").hexdigest()[:16]
        def execute(self, query):
            return [{"id": 1, "name": "Alice"}]

    state = run_query(
        user_query="show all users",
        adapter=MockAdapter(),
        max_retries=2,
    )

    assert state["final_status"] == "success"
    assert len(state["results"]) > 0
    assert state["result_summary"]
