"""Demo entry point: run the governed agent offline, no API keys.

Shows the four cases that matter:
  1. a viewer searching documents (allowed)
  2. a viewer fetching a record (allowed)
  3. a viewer trying a risky write (denied by role)
  4. an editor doing the same write (waits for approval, then runs
     once approved)

Usage:
    python run_demo.py
    python run_demo.py --db demo.db
"""

from __future__ import annotations

import argparse
import json
import os

from governed_mcp_agent.agent import GovernedAgent
from governed_mcp_agent.approvals import ApprovalStore
from governed_mcp_agent.audit import AuditStore
from governed_mcp_agent.policy import PolicyStore
from governed_mcp_agent.registry import ToolRegistry


def main() -> None:
    parser = argparse.ArgumentParser(description="Governed MCP agent demo.")
    parser.add_argument("--db", default="demo-audit.db")
    args = parser.parse_args()

    if os.path.exists(args.db):
        os.remove(args.db)
    registry = ToolRegistry()
    policy = PolicyStore.load()
    audit = AuditStore(args.db)
    approvals = ApprovalStore(args.db)
    agent = GovernedAgent(registry, policy, audit, approvals)

    print("== 1. Viewer searches documents (allowed) ==")
    result = agent.run("What is the intake policy?", role="viewer")
    print(result["response"])
    print()

    print("== 2. Viewer fetches a record (allowed) ==")
    result = agent.run("Fetch REC-001", role="viewer")
    print(result["response"])
    print()

    print("== 3. Viewer tries a risky write (denied by role) ==")
    result = agent.run("Update REC-002 status to closed", role="viewer")
    print(result["response"])
    print()

    print("== 4. Editor tries the same write (needs approval) ==")
    result = agent.run("Update REC-002 status to closed", role="editor")
    print(result["response"])
    approval_id = result["approval_id"]
    print()
    print(f"Approving request {approval_id} as a human approver...")
    approvals.decide(approval_id, approved=True, decided_by="demo-approver")
    result = agent.run(
        "Update REC-002 status to closed", role="editor", approval_id=approval_id
    )
    print(result["response"])
    print()

    print("== Audit log (every call, allowed or not) ==")
    for entry in audit.list_entries():
        print(
            f"  #{entry['id']} {entry['timestamp'][:19]} "
            f"{entry['tool']:16s} {entry['caller_role']:8s} "
            f"{entry['status']:16s} approval={entry['approval_id']}"
        )
    print()
    print("Full audit JSON:")
    print(json.dumps(audit.list_entries(), indent=2, default=str))


if __name__ == "__main__":
    main()
