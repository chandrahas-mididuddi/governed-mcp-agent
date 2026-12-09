"""Tests for the policy layer and the MCP tool registry."""

import pytest

from governed_mcp_agent.policy import PolicyStore
from governed_mcp_agent.registry import ToolRegistry


@pytest.fixture
def policy() -> PolicyStore:
    return PolicyStore.from_dict(
        {
            "viewer": ["search_documents", "fetch_record"],
            "editor": ["search_documents", "fetch_record", "update_record"],
        }
    )


@pytest.fixture
def registry() -> ToolRegistry:
    return ToolRegistry()


def test_viewer_can_search_and_fetch(policy):
    assert policy.is_allowed("viewer", "search_documents")
    assert policy.is_allowed("viewer", "fetch_record")


def test_viewer_cannot_update(policy):
    assert not policy.is_allowed("viewer", "update_record")


def test_editor_can_update(policy):
    assert policy.is_allowed("editor", "update_record")


def test_unknown_role_can_call_nothing(policy):
    assert not policy.is_allowed("stranger", "search_documents")
    assert policy.allowed_tools("stranger") == []


def test_unknown_tool_is_never_allowed(policy):
    assert not policy.is_allowed("editor", "delete_everything")


def test_allowed_tools_lists_exactly_the_role_tools(policy):
    assert policy.allowed_tools("viewer") == ["fetch_record", "search_documents"]
    assert policy.allowed_tools("editor") == [
        "fetch_record",
        "search_documents",
        "update_record",
    ]


def test_policy_loads_from_yaml(tmp_path):
    path = tmp_path / "policies.yaml"
    path.write_text("roles:\n  viewer:\n    - search_documents\n")
    loaded = PolicyStore.load(path)
    assert loaded.is_allowed("viewer", "search_documents")
    assert not loaded.is_allowed("viewer", "fetch_record")


def test_policy_load_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        PolicyStore.load(tmp_path / "nope.yaml")


def test_registry_has_three_tools(registry):
    assert [t.name for t in registry.list_tools()] == [
        "fetch_record",
        "search_documents",
        "update_record",
    ]


def test_only_update_is_risky(registry):
    risky = {t.name for t in registry.list_tools() if t.risky}
    assert risky == {"update_record"}


def test_mcp_tool_definitions_carry_json_schema(registry):
    mcp_tools = registry.to_mcp_tools()
    assert len(mcp_tools) == 3
    search = next(t for t in mcp_tools if t.name == "search_documents")
    assert search.inputSchema["type"] == "object"
    assert "query" in search.inputSchema["properties"]
    update = next(t for t in mcp_tools if t.name == "update_record")
    assert "record_id" in update.inputSchema["properties"]
    assert "field" in update.inputSchema["properties"]


def test_registry_get_unknown_tool_raises(registry):
    with pytest.raises(KeyError):
        registry.get("no_such_tool")
