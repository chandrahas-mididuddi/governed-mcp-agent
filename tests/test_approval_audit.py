"""Tests for the approval flow and the audit log, via the agent."""

import pytest

from governed_mcp_agent.agent import GovernedAgent
from governed_mcp_agent.approvals import ApprovalStore
from governed_mcp_agent.audit import AuditStore
from governed_mcp_agent.policy import PolicyStore
from governed_mcp_agent.registry import ToolRegistry


@pytest.fixture
def agent(tmp_path):
    db = str(tmp_path / "audit.db")
    policy = PolicyStore.load()
    registry = ToolRegistry()
    audit = AuditStore(db)
    approvals = ApprovalStore(db)
    return GovernedAgent(registry, policy, audit, approvals), audit, approvals


def test_read_tool_runs_without_approval(agent):
    governed, _, _ = agent
    result = governed.run("What is the intake policy?", role="viewer")
    assert result["status"] == "done"
    assert result["tool"] == "search_documents"
    assert result["result"]["total"] >= 1


def test_denied_call_is_logged_and_tool_never_runs(agent):
    governed, audit, _ = agent
    result = governed.run("Update REC-002 status to closed", role="viewer")
    assert result["status"] == "denied"
    entries = audit.list_entries(tool="update_record", status="denied")
    assert len(entries) == 1
    assert entries[0]["caller_role"] == "viewer"
    # The record was not changed.
    fetched = governed.registry.execute("fetch_record", {"record_id": "REC-002"})
    assert fetched["record"]["status"] == "in_progress"


def test_risky_tool_blocked_until_approved(agent):
    governed, audit, approvals = agent
    first = governed.run("Update REC-002 status to closed", role="editor")
    assert first["status"] == "awaiting_approval"
    approval_id = first["approval_id"]
    assert approval_id is not None
    # Still unchanged: nothing ran while approval was pending.
    fetched = governed.registry.execute("fetch_record", {"record_id": "REC-002"})
    assert fetched["record"]["status"] == "in_progress"
    # Pending approval exists and the audit log shows the wait.
    assert approvals.get(approval_id)["status"] == "pending"
    assert audit.list_entries(status="pending_approval")[0]["approval_id"] == approval_id
    # Approve, then run again with the approval id: now it executes.
    approvals.decide(approval_id, approved=True, decided_by="manager")
    second = governed.run(
        "Update REC-002 status to closed", role="editor", approval_id=approval_id
    )
    assert second["status"] == "done"
    assert second["result"]["record"]["status"] == "closed"
    # An approval can only be executed once.
    third = governed.run(
        "Update REC-002 status to closed", role="editor", approval_id=approval_id
    )
    assert third["status"] == "denied"


def test_rejected_approval_blocks_execution(agent):
    governed, _, approvals = agent
    first = governed.run("Update REC-003 status to closed", role="editor")
    approval_id = first["approval_id"]
    approvals.decide(approval_id, approved=False, decided_by="manager")
    second = governed.run(
        "Update REC-003 status to closed", role="editor", approval_id=approval_id
    )
    assert second["status"] == "denied"
    fetched = governed.registry.execute("fetch_record", {"record_id": "REC-003"})
    assert fetched["record"]["status"] == "open"


def test_approval_for_a_different_call_does_not_authorise(agent):
    governed, _, approvals = agent
    first = governed.run("Update REC-002 status to closed", role="editor")
    approval_id = first["approval_id"]
    approvals.decide(approval_id, approved=True, decided_by="manager")
    # Same approval id, different record: must be denied.
    other = governed.run(
        "Update REC-003 status to closed", role="editor", approval_id=approval_id
    )
    assert other["status"] == "denied"


def test_unknown_approval_id_is_denied(agent):
    governed, _, _ = agent
    result = governed.run(
        "Update REC-002 status to closed", role="editor", approval_id="doesnotexist"
    )
    assert result["status"] == "denied"


def test_every_call_is_audited(agent):
    governed, audit, _ = agent
    governed.run("What is the intake policy?", role="viewer")
    governed.run("Fetch REC-001", role="viewer")
    governed.run("Update REC-002 status to closed", role="viewer")
    entries = audit.list_entries()
    assert len(entries) == 3
    statuses = {entry["status"] for entry in entries}
    assert statuses == {"allowed", "denied"}
    for entry in entries:
        assert entry["tool"] in ("search_documents", "fetch_record", "update_record")
        assert entry["caller_role"] == "viewer"
        assert entry["timestamp"]


def test_audit_filters_by_role_and_status(agent):
    governed, audit, _ = agent
    governed.run("What is the intake policy?", role="viewer")
    governed.run("Update REC-002 status to closed", role="viewer")
    assert len(audit.list_entries(role="viewer", status="allowed")) == 1
    assert len(audit.list_entries(role="editor")) == 0
    assert len(audit.list_entries(status="denied")) == 1


def test_deciding_an_already_decided_approval_raises(agent):
    _, _, approvals = agent
    record = approvals.create(
        tool="update_record", caller_role="editor", caller="u", inputs={}
    )
    approvals.decide(record["id"], approved=True, decided_by="manager")
    with pytest.raises(ValueError):
        approvals.decide(record["id"], approved=False, decided_by="manager")


def test_fetch_of_missing_record_is_audited_as_error(agent):
    governed, audit, _ = agent
    result = governed.run("Fetch REC-999", role="viewer")
    assert result["status"] == "error"
    entries = audit.list_entries(tool="fetch_record", status="error")
    assert len(entries) == 1
    assert "record not found" in entries[0]["detail"]
