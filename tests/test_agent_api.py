"""Tests for the FastAPI endpoints."""

import pytest
from fastapi.testclient import TestClient

from governed_mcp_agent.app import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "audit.db"))
    with TestClient(app) as test_client:
        yield test_client


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_index_lists_tools_and_roles(client):
    body = client.get("/").json()
    assert body["tools"] == ["fetch_record", "search_documents", "update_record"]
    assert "viewer" in body["roles"] and "admin" in body["roles"]


def test_list_tools_shows_allowed_and_risky_flags(client):
    body = client.get("/tools", params={"role": "viewer"}).json()
    by_name = {t["name"]: t for t in body["tools"]}
    assert by_name["search_documents"]["allowed_for_role"] is True
    assert by_name["search_documents"]["risky"] is False
    assert by_name["update_record"]["allowed_for_role"] is False
    assert by_name["update_record"]["risky"] is True
    assert "query" in by_name["search_documents"]["input_schema"]["properties"]
    assert by_name["update_record"]["mcp_tool"]["name"] == "update_record"


def test_run_search_question(client):
    response = client.post(
        "/agent/run",
        json={"question": "What is the intake policy?", "role": "viewer"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "done"
    assert body["tool"] == "search_documents"
    assert body["result"]["total"] >= 1


def test_run_fetch_question(client):
    response = client.post(
        "/agent/run", json={"question": "Fetch REC-001", "role": "viewer"}
    )
    assert response.status_code == 200
    assert response.json()["result"]["record"]["record_id"] == "REC-001"


def test_run_denied_for_wrong_role(client):
    response = client.post(
        "/agent/run",
        json={"question": "Update REC-002 status to closed", "role": "viewer"},
    )
    assert response.status_code == 403
    assert "not allowed" in response.json()["detail"]


def test_full_approval_flow_over_http(client):
    # 1. Editor asks for a risky write: 202 with a pending approval id.
    first = client.post(
        "/agent/run",
        json={"question": "Update REC-002 status to closed", "role": "editor"},
    )
    assert first.status_code == 200
    assert first.json()["status"] == "awaiting_approval"
    approval_id = first.json()["approval_id"]

    # 2. It shows up in the pending list.
    pending = client.get("/approvals").json()["pending"]
    assert [p["id"] for p in pending] == [approval_id]

    # 3. Approve it.
    approved = client.post(
        f"/approvals/{approval_id}/approve", json={"decided_by": "manager"}
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    # 4. Execute the approved call exactly once.
    executed = client.post(
        "/agent/execute-approved", json={"approval_id": approval_id}
    )
    assert executed.status_code == 200
    assert executed.json()["result"]["record"]["status"] == "closed"

    # 5. A second execution is refused.
    again = client.post("/agent/execute-approved", json={"approval_id": approval_id})
    assert again.status_code == 409

    # 6. The audit log shows the whole story.
    entries = client.get("/audit", params={"tool": "update_record"}).json()["entries"]
    statuses = {e["status"] for e in entries}
    assert {"pending_approval", "approved", "allowed"} <= statuses


def test_reject_flow_over_http(client):
    first = client.post(
        "/agent/run",
        json={"question": "Update REC-003 status to closed", "role": "editor"},
    )
    approval_id = first.json()["approval_id"]
    rejected = client.post(
        f"/approvals/{approval_id}/reject", json={"decided_by": "manager"}
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    # A rejected approval cannot be executed.
    response = client.post(
        "/agent/execute-approved", json={"approval_id": approval_id}
    )
    assert response.status_code == 409


def test_approve_unknown_approval_is_404(client):
    response = client.post("/approvals/nope123/approve", json={})
    assert response.status_code == 404


def test_approve_twice_is_409(client):
    first = client.post(
        "/agent/run",
        json={"question": "Update REC-002 status to closed", "role": "editor"},
    )
    approval_id = first.json()["approval_id"]
    assert client.post(f"/approvals/{approval_id}/approve", json={}).status_code == 200
    assert client.post(f"/approvals/{approval_id}/approve", json={}).status_code == 409


def test_audit_endpoints(client):
    client.post(
        "/agent/run",
        json={"question": "What is the intake policy?", "role": "viewer"},
    )
    entries = client.get("/audit").json()["entries"]
    assert len(entries) == 1
    assert entries[0]["tool"] == "search_documents"
    assert entries[0]["status"] == "allowed"
    one = client.get(f"/audit/{entries[0]['id']}").json()
    assert one["inputs"]["query"] == "What is the intake policy?"
    assert client.get("/audit/999999").status_code == 404


def test_run_validates_question(client):
    response = client.post("/agent/run", json={"question": "", "role": "viewer"})
    assert response.status_code == 422
