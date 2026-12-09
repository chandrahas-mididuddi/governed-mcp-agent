"""Tests for Pydantic validation and the three demo tools."""

import pytest
from pydantic import ValidationError

from governed_mcp_agent.models import (
    FetchRecordInput,
    SearchDocumentsInput,
    UpdateRecordInput,
)
from governed_mcp_agent.registry import ToolRegistry
from governed_mcp_agent.tools import RecordNotFoundError


@pytest.fixture
def registry() -> ToolRegistry:
    return ToolRegistry()


def test_search_input_rejects_empty_query():
    with pytest.raises(ValidationError):
        SearchDocumentsInput(query="")


def test_search_input_rejects_top_k_out_of_range():
    with pytest.raises(ValidationError):
        SearchDocumentsInput(query="intake", top_k=0)
    with pytest.raises(ValidationError):
        SearchDocumentsInput(query="intake", top_k=99)


def test_fetch_input_rejects_bad_record_id():
    with pytest.raises(ValidationError):
        FetchRecordInput(record_id="123")
    with pytest.raises(ValidationError):
        FetchRecordInput(record_id="REC-1")


def test_update_input_rejects_bad_field():
    with pytest.raises(ValidationError):
        UpdateRecordInput(record_id="REC-001", field="title", value="x")


def test_update_input_rejects_empty_value():
    with pytest.raises(ValidationError):
        UpdateRecordInput(record_id="REC-001", field="status", value="")


def test_search_finds_matching_documents(registry):
    result = registry.execute("search_documents", {"query": "intake form"})
    assert result["total"] >= 1
    assert result["results"][0]["doc_id"] == "DOC-001"


def test_search_with_no_match_returns_empty(registry):
    result = registry.execute("search_documents", {"query": "zebra"})
    assert result["total"] == 0
    assert result["results"] == []


def test_search_respects_top_k(registry):
    result = registry.execute("search_documents", {"query": "patient", "top_k": 1})
    assert len(result["results"]) == 1


def test_fetch_returns_record(registry):
    result = registry.execute("fetch_record", {"record_id": "REC-001"})
    assert result["record"]["title"] == "Referral for cardiology review"
    assert result["record"]["status"] == "open"


def test_fetch_missing_record_raises(registry):
    with pytest.raises(RecordNotFoundError):
        registry.execute("fetch_record", {"record_id": "REC-999"})


def test_update_changes_the_record(registry):
    result = registry.execute(
        "update_record",
        {"record_id": "REC-001", "field": "status", "value": "closed"},
    )
    assert result["record"]["status"] == "closed"
    assert result["previous_value"] == "open"
    assert result["updated_field"] == "status"
    # The change sticks in the data store.
    fetched = registry.execute("fetch_record", {"record_id": "REC-001"})
    assert fetched["record"]["status"] == "closed"


def test_update_rejects_invalid_status_value(registry):
    with pytest.raises(ValueError, match="status must be one of"):
        registry.execute(
            "update_record",
            {"record_id": "REC-001", "field": "status", "value": "banana"},
        )


def test_execute_validates_inputs_before_running(registry):
    with pytest.raises(ValidationError):
        registry.execute("search_documents", {"query": ""})


def test_execute_unknown_tool_raises(registry):
    with pytest.raises(KeyError):
        registry.execute("no_such_tool", {})
