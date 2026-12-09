"""LangGraph agent loop with governance at every step.

Flow: plan -> check permissions -> maybe request approval -> call tool
-> respond. A denied call and a call waiting on approval both stop
before the tool runs, and both are written to the audit log.

The "reasoning" step uses FakeLLM, a local rule-based planner that
turns a question into a tool call. It needs no API key and makes no
network calls, so the demo and the tests run fully offline.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal, Optional, TypedDict

from langgraph.graph import END, StateGraph

from .approvals import ApprovalStore
from .audit import AuditStore
from .policy import PolicyStore
from .registry import ToolRegistry

_RECORD_ID_RE = re.compile(r"REC-\d{3}", re.IGNORECASE)
_UPDATE_WORDS = ("update", "change", "set ", "reassign", "close", "mark ")
_FETCH_WORDS = ("fetch", "get ", "show", "find record", "look up", "retrieve")


class FakeLLM:
    """Local planner: turns a plain question into a tool call.

    Returns a dict with ``tool`` and ``inputs``. It only plans calls
    for tools in the registry; anything it cannot parse becomes a
    document search for the question itself.
    """

    def plan(self, question: str, tool_names: list[str]) -> dict[str, Any]:
        text = question.strip()
        lowered = text.lower()
        record_match = _RECORD_ID_RE.search(text)
        record_id = record_match.group(0).upper() if record_match else None

        if record_id and "update_record" in tool_names and any(
            word in lowered for word in _UPDATE_WORDS
        ):
            return {
                "tool": "update_record",
                "inputs": self._parse_update(text, record_id),
            }
        if record_id and "fetch_record" in tool_names and any(
            word in lowered for word in _FETCH_WORDS
        ):
            return {"tool": "fetch_record", "inputs": {"record_id": record_id}}
        if record_id and "fetch_record" in tool_names:
            # A bare record id is most likely a fetch request.
            return {"tool": "fetch_record", "inputs": {"record_id": record_id}}
        return {"tool": "search_documents", "inputs": {"query": text, "top_k": 5}}

    @staticmethod
    def _parse_update(text: str, record_id: str) -> dict[str, Any]:
        lowered = text.lower()
        if "owner" in lowered:
            field: Literal["status", "owner", "notes"] = "owner"
        elif "note" in lowered:
            field = "notes"
        else:
            field = "status"
        value = ""
        to_match = re.search(r"\bto\s+(.+)$", text, re.IGNORECASE)
        if to_match:
            value = to_match.group(1).strip().strip(".").strip("\"'")
        if field == "status" and value:
            # Normalise "in progress" to the stored value "in_progress".
            value = value.lower().replace(" ", "_")
        return {"record_id": record_id, "field": field, "value": value}


class AgentState(TypedDict, total=False):
    question: str
    role: str
    caller: str
    approval_id: Optional[str]
    tool_name: str
    tool_inputs: dict[str, Any]
    approval_request_id: Optional[str]
    result: Optional[dict[str, Any]]
    status: str
    response: str
    audit_id: Optional[int]


class GovernedAgent:
    """Runs the governed agent loop for one question."""

    def __init__(
        self,
        registry: ToolRegistry,
        policy: PolicyStore,
        audit: AuditStore,
        approvals: ApprovalStore,
        planner: Optional[FakeLLM] = None,
    ) -> None:
        self.registry = registry
        self.policy = policy
        self.audit = audit
        self.approvals = approvals
        self.planner = planner or FakeLLM()
        self.graph = self._build_graph()

    def _build_graph(self) -> Any:
        graph: StateGraph = StateGraph(AgentState)
        graph.add_node("plan", self._plan)
        graph.add_node("check_permission", self._check_permission)
        graph.add_node("check_approval", self._check_approval)
        graph.add_node("call_tool", self._call_tool)
        graph.add_node("respond", self._respond)
        graph.set_entry_point("plan")
        graph.add_edge("plan", "check_permission")
        graph.add_conditional_edges(
            "check_permission",
            lambda state: "end" if state["status"] == "denied" else "continue",
            {"end": END, "continue": "check_approval"},
        )
        graph.add_conditional_edges(
            "check_approval",
            lambda state: (
                "end"
                if state["status"] in ("awaiting_approval", "denied")
                else "continue"
            ),
            {"end": END, "continue": "call_tool"},
        )
        graph.add_edge("call_tool", "respond")
        graph.add_edge("respond", END)
        return graph.compile()

    def run(
        self,
        question: str,
        role: str = "viewer",
        caller: str = "demo-user",
        approval_id: Optional[str] = None,
    ) -> dict[str, Any]:
        final = self.graph.invoke(
            {
                "question": question,
                "role": role,
                "caller": caller,
                "approval_id": approval_id,
            }
        )
        return {
            "status": final.get("status", "error"),
            "response": final.get("response", ""),
            "tool": final.get("tool_name"),
            "inputs": final.get("tool_inputs"),
            "result": final.get("result"),
            "approval_id": final.get("approval_request_id") or approval_id,
            "audit_id": final.get("audit_id"),
        }

    # -- graph nodes ----------------------------------------------------

    def _plan(self, state: AgentState) -> dict[str, Any]:
        plan = self.planner.plan(
            state["question"], [t.name for t in self.registry.list_tools()]
        )
        return {"tool_name": plan["tool"], "tool_inputs": plan["inputs"]}

    def _check_permission(self, state: AgentState) -> dict[str, Any]:
        role = state["role"]
        tool_name = state["tool_name"]
        if not self.policy.is_allowed(role, tool_name):
            audit_id = self.audit.log(
                tool=tool_name,
                caller_role=role,
                caller=state["caller"],
                inputs=state["tool_inputs"],
                status="denied",
                detail=f"role {role!r} is not allowed to call {tool_name!r}",
            )
            return {
                "status": "denied",
                "response": (
                    f"Denied: role {role!r} is not allowed to call "
                    f"tool {tool_name!r}. This attempt has been logged."
                ),
                "audit_id": audit_id,
            }
        return {"status": "allowed"}

    def _check_approval(self, state: AgentState) -> dict[str, Any]:
        tool = self.registry.get(state["tool_name"])
        if not tool.risky:
            return {"status": "allowed"}
        approval_id = state.get("approval_id")
        if approval_id:
            approval = self.approvals.get(approval_id)
            if approval is None:
                return self._deny_with_audit(
                    state, f"approval {approval_id!r} does not exist"
                )
            if approval["status"] != "approved":
                return self._deny_with_audit(
                    state,
                    f"approval {approval_id} is {approval['status']}, not approved",
                )
            if (
                approval["tool"] != state["tool_name"]
                or approval["inputs"] != state["tool_inputs"]
                or approval["caller_role"] != state["role"]
            ):
                return self._deny_with_audit(
                    state,
                    f"approval {approval_id} does not match this tool call",
                )
            if approval["executed"]:
                return self._deny_with_audit(
                    state, f"approval {approval_id} has already been executed"
                )
            return {"status": "allowed"}
        # No approval supplied: create one and stop here.
        approval = self.approvals.create(
            tool=state["tool_name"],
            caller_role=state["role"],
            caller=state["caller"],
            inputs=state["tool_inputs"],
        )
        audit_id = self.audit.log(
            tool=state["tool_name"],
            caller_role=state["role"],
            caller=state["caller"],
            inputs=state["tool_inputs"],
            status="pending_approval",
            approval_id=approval["id"],
            detail="risky tool: waiting for a human approval",
        )
        return {
            "status": "awaiting_approval",
            "approval_request_id": approval["id"],
            "response": (
                f"Tool {state['tool_name']!r} is risky and needs a human "
                f"approval first. Approval request {approval['id']} is "
                "pending. Approve it, then run again with that approval id."
            ),
            "audit_id": audit_id,
        }

    def _deny_with_audit(self, state: AgentState, detail: str) -> dict[str, Any]:
        audit_id = self.audit.log(
            tool=state["tool_name"],
            caller_role=state["role"],
            caller=state["caller"],
            inputs=state["tool_inputs"],
            status="denied",
            approval_id=state.get("approval_id"),
            detail=detail,
        )
        return {
            "status": "denied",
            "response": f"Denied: {detail}. This attempt has been logged.",
            "audit_id": audit_id,
        }

    def _call_tool(self, state: AgentState) -> dict[str, Any]:
        tool_name = state["tool_name"]
        try:
            result = self.registry.execute(tool_name, state["tool_inputs"])
        except Exception as exc:  # validation errors, missing records, ...
            audit_id = self.audit.log(
                tool=tool_name,
                caller_role=state["role"],
                caller=state["caller"],
                inputs=state["tool_inputs"],
                status="error",
                approval_id=state.get("approval_id"),
                detail=str(exc),
            )
            return {
                "status": "error",
                "response": f"Tool {tool_name!r} failed: {exc}",
                "audit_id": audit_id,
            }
        approval_id = state.get("approval_id")
        if approval_id:
            self.approvals.mark_executed(approval_id)
        audit_id = self.audit.log(
            tool=tool_name,
            caller_role=state["role"],
            caller=state["caller"],
            inputs=state["tool_inputs"],
            status="allowed",
            approval_id=approval_id,
            detail="tool ran after permission and approval checks passed",
        )
        return {"status": "allowed", "result": result, "audit_id": audit_id}

    def _respond(self, state: AgentState) -> dict[str, Any]:
        if state.get("status") == "error":
            return {}
        return {
            "status": "done",
            "response": (
                f"Ran tool {state['tool_name']!r} as role "
                f"{state['role']!r}.\n"
                f"Result:\n{json.dumps(state.get('result'), indent=2)}"
            ),
        }
