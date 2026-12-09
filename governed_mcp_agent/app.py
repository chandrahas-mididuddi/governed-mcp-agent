"""FastAPI service for the governed MCP agent.

Endpoints:
    GET  /                              -- service info
    GET  /health                        -- liveness
    GET  /tools?role=viewer             -- MCP tools, with allowed/risky flags
    POST /agent/run                     -- run one question through the agent
    POST /agent/execute-approved        -- execute an approved risky call once
    GET  /approvals                     -- pending approval requests
    GET  /approvals/{approval_id}       -- one approval request
    POST /approvals/{approval_id}/approve
    POST /approvals/{approval_id}/reject
    GET  /audit                         -- audit log, newest first
    GET  /audit/{entry_id}              -- one audit entry

Run with:  uvicorn governed_mcp_agent.app:app --reload
Set GOVERNED_DB to change the SQLite path (default audit.db) and
GOVERNED_POLICIES to point at a different policies.yaml.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query

from .agent import GovernedAgent
from .approvals import ApprovalStore
from .audit import AuditStore
from .models import (
    AgentRunRequest,
    ApprovalDecisionRequest,
    ExecuteApprovedRequest,
)
from .policy import PolicyStore
from .registry import ToolRegistry

DB_PATH = os.environ.get("GOVERNED_DB", "audit.db")
POLICIES_PATH = os.environ.get("GOVERNED_POLICIES")


def create_app(
    db_path: str = DB_PATH, policies_path: str | Path | None = POLICIES_PATH
) -> FastAPI:
    policy = PolicyStore.load(policies_path)
    registry = ToolRegistry()
    audit = AuditStore(db_path)
    approvals = ApprovalStore(db_path)
    agent = GovernedAgent(registry, policy, audit, approvals)

    app = FastAPI(
        title="Governed MCP Agent",
        description=(
            "An MCP tool-calling agent with role checks, human approval "
            "for risky tools, and an audit log for every call."
        ),
        version="0.1.0",
    )

    @app.get("/")
    def index() -> dict:
        return {
            "service": "governed-mcp-agent",
            "tools": [t.name for t in registry.list_tools()],
            "roles": policy.roles,
        }

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/tools")
    def list_tools(role: str = Query(default="viewer")) -> dict:
        allowed = set(policy.allowed_tools(role))
        return {
            "role": role,
            "tools": [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "risky": tool.risky,
                    "allowed_for_role": tool.name in allowed,
                    "input_schema": tool.input_model.model_json_schema(),
                    "mcp_tool": tool.to_mcp_tool().model_dump(),
                }
                for tool in registry.list_tools()
            ],
        }

    @app.post("/agent/run")
    def run_agent(request: AgentRunRequest) -> dict:
        result = agent.run(
            question=request.question,
            role=request.role,
            caller=request.caller,
            approval_id=request.approval_id,
        )
        status = result["status"]
        if status == "denied":
            raise HTTPException(status_code=403, detail=result["response"])
        if status == "awaiting_approval":
            return {
                "status": status,
                "response": result["response"],
                "tool": result["tool"],
                "inputs": result["inputs"],
                "approval_id": result["approval_id"],
                "audit_id": result["audit_id"],
            }
        if status == "error":
            raise HTTPException(status_code=422, detail=result["response"])
        return result

    @app.post("/agent/execute-approved")
    def execute_approved(request: ExecuteApprovedRequest) -> dict:
        approval = approvals.get(request.approval_id)
        if approval is None:
            raise HTTPException(
                status_code=404, detail=f"approval {request.approval_id!r} not found"
            )
        if approval["status"] != "approved":
            raise HTTPException(
                status_code=409,
                detail=f"approval is {approval['status']}, not approved",
            )
        if approval["executed"]:
            raise HTTPException(
                status_code=409, detail="approval has already been executed"
            )
        if not policy.is_allowed(approval["caller_role"], approval["tool"]):
            raise HTTPException(
                status_code=403,
                detail="role is no longer allowed to call this tool",
            )
        try:
            result = registry.execute(approval["tool"], approval["inputs"])
        except Exception as exc:
            audit.log(
                tool=approval["tool"],
                caller_role=approval["caller_role"],
                caller=request.caller,
                inputs=approval["inputs"],
                status="error",
                approval_id=approval["id"],
                detail=str(exc),
            )
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        approvals.mark_executed(approval["id"])
        audit_id = audit.log(
            tool=approval["tool"],
            caller_role=approval["caller_role"],
            caller=request.caller,
            inputs=approval["inputs"],
            status="allowed",
            approval_id=approval["id"],
            detail="approved risky tool executed via /agent/execute-approved",
        )
        return {
            "status": "done",
            "tool": approval["tool"],
            "result": result,
            "audit_id": audit_id,
        }

    @app.get("/approvals")
    def list_approvals() -> dict:
        return {"pending": approvals.list_pending()}

    @app.get("/approvals/{approval_id}")
    def get_approval(approval_id: str) -> dict:
        record = approvals.get(approval_id)
        if record is None:
            raise HTTPException(status_code=404, detail="approval not found")
        return record

    @app.post("/approvals/{approval_id}/approve")
    def approve(approval_id: str, request: ApprovalDecisionRequest) -> dict:
        try:
            record = approvals.decide(
                approval_id,
                approved=True,
                decided_by=request.decided_by,
                note=request.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if record is None:
            raise HTTPException(status_code=404, detail="approval not found")
        audit.log(
            tool=record["tool"],
            caller_role=record["caller_role"],
            caller=record["caller"],
            inputs=record["inputs"],
            status="approved",
            approval_id=record["id"],
            detail=f"approved by {request.decided_by}",
        )
        return record

    @app.post("/approvals/{approval_id}/reject")
    def reject(approval_id: str, request: ApprovalDecisionRequest) -> dict:
        try:
            record = approvals.decide(
                approval_id,
                approved=False,
                decided_by=request.decided_by,
                note=request.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if record is None:
            raise HTTPException(status_code=404, detail="approval not found")
        audit.log(
            tool=record["tool"],
            caller_role=record["caller_role"],
            caller=record["caller"],
            inputs=record["inputs"],
            status="rejected",
            approval_id=record["id"],
            detail=f"rejected by {request.decided_by}",
        )
        return record

    @app.get("/audit")
    def list_audit(
        limit: int = Query(default=100, ge=1, le=500),
        role: Optional[str] = None,
        tool: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        return {
            "entries": audit.list_entries(
                limit=limit, role=role, tool=tool, status=status
            )
        }

    @app.get("/audit/{entry_id}")
    def get_audit_entry(entry_id: int) -> dict:
        entry = audit.get(entry_id)
        if entry is None:
            raise HTTPException(status_code=404, detail="audit entry not found")
        return entry

    return app


app = create_app()
