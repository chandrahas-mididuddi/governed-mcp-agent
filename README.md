# governed-mcp-agent

Governed MCP agent: role-checked tools, human approval for risky writes, and a full audit log.

A portfolio project. It is **not** a production system and has **no
affiliation with any company** — the data is about a fictional clinic
("Harbor Clinic"), and the agent's "reasoning" is a local rule-based
planner, so everything runs offline with no API keys.

## The idea in one paragraph

An agent that can call tools is only useful if you can say who is
allowed to call what, and prove afterwards what happened. This repo
does that in a small, readable way: a YAML policy file says which
roles may call which tools, every call is checked against it before
it runs, tools marked risky need a human to approve them first, and
every attempt — allowed, denied, waiting, approved, rejected, failed —
is written to a SQLite audit log.

## What it does

- **MCP tool registry** (`governed_mcp_agent/registry.py`) — three
  demo tools registered with real MCP tool definitions from the
  Python MCP SDK (`mcp.types.Tool`), each with Pydantic input and
  output models. Inputs are validated before a tool runs, outputs
  are validated before they are returned.
- **Role-based permissions** (`policy.py`, `policies.yaml`) — a plain
  YAML file maps roles to allowed tools. `viewer` and `analyst` can
  read; `editor` and `admin` can also write. A role that isn't
  listed can call nothing. Every call is checked; denied calls are
  logged and return a clear denial.
- **Human-in-the-loop approval** (`approvals.py`) — the write tool
  is marked risky, so even an allowed role can't run it straight
  away. The agent creates an approval request, a human approves or
  rejects it through the API, and an approved request executes
  exactly once. An approval for one call never authorises a
  different call.
- **Audit log** (`audit.py`) — one SQLite row per call attempt:
  tool, caller role, inputs, outcome, approval id, timestamp.
- **LangGraph agent loop** (`agent.py`) — plan → check permissions
  → maybe request approval → call tool → respond. Denied calls and
  calls waiting on approval stop before the tool runs.
- **FastAPI service** (`app.py`) — run the agent, list tools,
  approve/reject pending calls, execute an approved call, and read
  the audit log.

## The demo tools

| Tool | What it does | Risky? | Roles |
|---|---|---|---|
| `search_documents` | Keyword search over 6 fictional clinic documents | No | viewer, analyst, editor, admin |
| `fetch_record` | Fetch one record by id, e.g. `REC-001` | No | viewer, analyst, editor, admin |
| `update_record` | Change one field (`status`, `owner`, `notes`) of one record | Yes — needs approval | editor, admin |

## Architecture

```
question
   │  LangGraph: plan (local planner, no API key)
   ├─ check permissions (policies.yaml)
   │     └─ denied ──► audit log, stop
   ├─ check approval (risky tools only)
   │     └─ no approval ──► approval request, audit log, stop
   ├─ call tool (MCP registry, Pydantic-validated)
   └─ respond
        │
        ▼
   SQLite: audit_log + approvals
        │
        ▼
   FastAPI: /agent/run, /approvals, /audit, /tools
```

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Run the offline demo (no API keys, no network)
python run_demo.py

# Start the API (http://127.0.0.1:8000)
uvicorn governed_mcp_agent.app:app --reload

# Docker
docker build -t governed-mcp-agent .
docker run -p 8000:8000 governed-mcp-agent
```

## Example output

Real output of `python run_demo.py`:

```
== 1. Viewer searches documents (allowed) ==
Ran tool 'search_documents' as role 'viewer'.
Result: { "results": [{ "doc_id": "DOC-001", "title": "Intake policy", ... }], "total": 1 }

== 2. Viewer fetches a record (allowed) ==
Ran tool 'fetch_record' as role 'viewer'.
Result: { "record": { "record_id": "REC-001", "title": "Referral for cardiology review", "status": "open", ... } }

== 3. Viewer tries a risky write (denied by role) ==
Denied: role 'viewer' is not allowed to call tool 'update_record'. This attempt has been logged.

== 4. Editor tries the same write (needs approval) ==
Tool 'update_record' is risky and needs a human approval first. Approval request a26110308f93 is pending. Approve it, then run again with that approval id.

Approving request a26110308f93 as a human approver...
Ran tool 'update_record' as role 'editor'.
Result: { "record": { "record_id": "REC-002", "status": "closed", ... }, "updated_field": "status", "previous_value": "in_progress" }

== Audit log (every call, allowed or not) ==
  #5 ... update_record    editor   allowed          approval=a26110308f93
  #4 ... update_record    editor   pending_approval approval=a26110308f93
  #3 ... update_record    viewer   denied           approval=None
  #2 ... fetch_record     viewer   allowed          approval=None
  #1 ... search_documents viewer   allowed          approval=None
```

## Using the API

```bash
# What can a viewer call?
curl "http://127.0.0.1:8000/tools?role=viewer"

# Ask a question (search and fetch run straight away)
curl -X POST http://127.0.0.1:8000/agent/run \
  -H "Content-Type: application/json" \
  -d '{"question": "What is the intake policy?", "role": "viewer"}'

# A risky write returns a pending approval id instead of running
curl -X POST http://127.0.0.1:8000/agent/run \
  -H "Content-Type: application/json" \
  -d '{"question": "Update REC-002 status to closed", "role": "editor"}'

# Approve it, then execute it (or re-run /agent/run with the approval id)
curl -X POST http://127.0.0.1:8000/approvals/<approval_id>/approve \
  -H "Content-Type: application/json" -d '{"decided_by": "manager"}'
curl -X POST http://127.0.0.1:8000/agent/execute-approved \
  -H "Content-Type: application/json" -d '{"approval_id": "<approval_id>"}'

# Read the audit log
curl "http://127.0.0.1:8000/audit?status=denied"
```

## API reference

| Method & path | Description |
|---|---|
| `GET /` | Service info: tools and roles |
| `GET /health` | Liveness |
| `GET /tools?role=viewer` | MCP tools with risky/allowed flags and input schemas |
| `POST /agent/run` `{"question", "role", "caller", "approval_id?"}` | Run one question; 403 if denied, 200 with `awaiting_approval` if a risky call needs approval |
| `POST /agent/execute-approved` `{"approval_id"}` | Execute an approved risky call once; 409 if already executed or not approved |
| `GET /approvals` | Pending approval requests |
| `GET /approvals/{approval_id}` | One approval request |
| `POST /approvals/{approval_id}/approve` | Approve a pending request |
| `POST /approvals/{approval_id}/reject` | Reject a pending request |
| `GET /audit?limit=100&role=&tool=&status=` | Audit log, newest first |
| `GET /audit/{entry_id}` | One audit entry |

Set `GOVERNED_DB` to change the SQLite path (default `audit.db`)
and `GOVERNED_POLICIES` to point at a different `policies.yaml`.

## Changing the policy

Edit `policies.yaml` — it's just role names and tool names:

```yaml
roles:
  viewer:
    - search_documents
    - fetch_record
  editor:
    - search_documents
    - fetch_record
    - update_record
```

To add a tool, register it in `registry.py` with its Pydantic
models, mark it `risky=True` if a human should approve it, and add
it to the roles that may call it. Nothing else needs to change: the
agent, the approval flow and the audit log all go through the
registry.

## Using it in your own code

```python
from governed_mcp_agent.agent import GovernedAgent
from governed_mcp_agent.approvals import ApprovalStore
from governed_mcp_agent.audit import AuditStore
from governed_mcp_agent.policy import PolicyStore
from governed_mcp_agent.registry import ToolRegistry

registry = ToolRegistry()
agent = GovernedAgent(
    registry,
    PolicyStore.load(),
    AuditStore("audit.db"),
    ApprovalStore("audit.db"),
)

result = agent.run("What is the intake policy?", role="viewer")
print(result["status"], result["response"])

# A risky write stops for approval first.
pending = agent.run("Update REC-002 status to closed", role="editor")
print(pending["status"], pending["approval_id"])
```

## Tests

```bash
pip install -r requirements.txt
pytest -v
```

48 tests covering permission allow/deny, Pydantic validation,
the approval flow (risky tool blocked until approved, rejected
approvals, approvals that don't match the call, single execution),
audit log recording and filtering, and the FastAPI endpoints
(including the full approve-then-execute flow over HTTP).

## Limitations

- **The planner is rule-based, not a language model.** It matches
  record ids and a few keywords to pick a tool. It keeps the demo
  offline and deterministic, but it won't understand free-form
  requests the way a hosted model would. Swap `FakeLLM` in
  `agent.py` for a real model call if you need that.
- **The policy file is loaded at startup.** Editing `policies.yaml`
  needs an app restart to take effect.
- **Approvals are single-use and in-process.** The approval queue
  and audit log live in one SQLite file; that is fine for a demo,
  but a shared deployment would want a proper database and
  per-user authentication — the API currently takes the caller's
  role as a request field and does not authenticate it.
- **Search is keyword matching**, not embeddings — fine for six
  demo documents, not a substitute for a real search index.
- **SQLite is single-writer**; the stores are guarded by locks,
  but this is a local demo store, not a replacement for a
  production audit backend.

## License

MIT — see [LICENSE](LICENSE).
