# NL2DB — Natural Language to Database Query Engine

A multi-agent system that translates plain English questions into database queries and returns human-readable answers. Built with **LangGraph** + **Claude**.

---

## Architecture

```
User Query
    │
    ▼
Orchestrator  ──── checks context store ────┐
    │                                        │
    │ no schema yet                          │ schema ready
    ▼                                        ▼
Memory Agent                           Query Agent
  • Introspects DB schema                • Reads schema from state
  • Computes schema_hash                 • Calls Claude to generate SQL/MQL
  • Writes to context store              • Executes via DB adapter
    │                                    • Detects staleness on failure
    └──── schema_ready=True ────────────► Orchestrator
                                              │
                                    ┌─────────┴──────────┐
                                    │ stale? retry memory │ done? return result
                                    └─────────────────────┘
```

### Agents

| Agent | Role |
|-------|------|
| **Orchestrator** | Routing only — reads state flags, decides next node |
| **Memory Agent** | DB introspection — writes schema snapshot to state |
| **Query Agent** | Query generation (Claude) + execution + staleness detection |

### Context store (LangGraph state)

The state dict is the **only** communication channel between agents. Key fields:

| Field | Written by | Read by |
|-------|-----------|---------|
| `schema_snapshot` | Memory agent | Query agent |
| `schema_hash` | Memory agent | Query agent (staleness check) |
| `schema_ready` | Memory agent | Orchestrator |
| `query_succeeded` | Query agent | Orchestrator |
| `schema_stale` | Query agent | Orchestrator |
| `results` / `result_summary` | Query agent | Caller |

---

## Project structure

```
nl2db/
├── main.py                   # CLI entry point (interactive REPL)
├── requirements.txt
├── .env.example
│
├── core/
│   ├── state.py              # AgentState TypedDict — shared by all nodes
│   └── graph.py              # LangGraph graph: nodes, edges, run_query()
│
├── agents/
│   ├── memory_agent.py       # Introspects DB, populates context
│   └── query_agent.py        # Generates + executes queries via Claude
│
├── adapters/
│   ├── base.py               # Abstract DBAdapter interface
│   ├── postgres.py           # PostgreSQL implementation (psycopg2)
│   ├── mongo.py              # MongoDB implementation (pymongo)
│   └── __init__.py           # get_adapter() factory + registry
│
├── examples/
│   ├── mock_demo.py          # Runs without a real DB (uses MockAdapter)
│   ├── postgres_demo.py      # Live PostgreSQL demo
│   └── mongo_demo.py         # Live MongoDB demo
│
└── tests/
    └── test_graph.py         # Unit + integration tests
```

---

## Setup

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Set environment variables
cp .env.example .env
# Edit .env — add your ANTHROPIC_API_KEY and DB connection string

# 3. Quick test (no real DB needed)
ANTHROPIC_API_KEY=sk-... python examples/mock_demo.py
```

---

## Usage

### Interactive REPL (PostgreSQL)

```bash
python main.py --db postgresql --dsn "postgresql://user:pass@localhost:5432/mydb"
```

### Interactive REPL (MongoDB)

```bash
python main.py --db mongodb --uri "mongodb://localhost:27017" --mongo-db mydb
```

### Single query (non-interactive)

```bash
python main.py --db postgresql --dsn "..." --query "How many orders were placed last month?"
```

### As a library

```python
from adapters.postgres import PostgresAdapter
from core.graph import run_query

adapter = PostgresAdapter(dsn="postgresql://...")
state = run_query("Show top 10 customers by revenue", adapter=adapter)

print(state["result_summary"])   # plain-English answer
print(state["results"])          # raw rows as list[dict]
print(state["generated_query"])  # the SQL that was executed
```

---

## Adding a new database

1. Create `adapters/mysql.py` (or any DB) implementing `DBAdapter`:

```python
from adapters.base import DBAdapter

class MySQLAdapter(DBAdapter):
    @property
    def db_type(self) -> str: return "mysql"

    @property
    def dialect(self) -> str: return "sql"

    def introspect(self): ...
    def get_relationships(self): ...
    def schema_hash(self): ...
    def execute(self, query): ...
```

2. Register it:

```python
from adapters import register_adapter
from adapters.mysql import MySQLAdapter

register_adapter("mysql", MySQLAdapter)
```

That's it. No agent code changes needed.

---

## Staleness detection

The memory agent computes a `schema_hash` (SHA-256 of column metadata) on every introspection run and stores it in state. If the query agent gets an execution error, it recomputes the live hash and compares:

- **Hash matches** → the query itself is wrong → halt with no_results
- **Hash differs** → schema changed → re-trigger memory agent to refresh
- **Retry count > max_retries** → halt regardless

---

## Running tests

```bash
# Routing and unit tests (no API key needed)
pytest tests/ -v -k "not test_full_graph"

# Full integration test (requires ANTHROPIC_API_KEY)
pytest tests/ -v
```
