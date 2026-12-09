"""governed-mcp-agent: an MCP tool-calling agent with role checks,
human approval for risky tools, and an audit log for every call.

Public API:
    PolicyStore, is_allowed / allowed_tools
    ToolRegistry, build_default_registry, ToolDefinition
    DemoData, search_documents, fetch_record, update_record
    AuditStore, ApprovalStore
    GovernedAgent, FakeLLM
    create_app, app
"""

from .agent import FakeLLM, GovernedAgent
from .approvals import ApprovalStore
from .audit import AuditStore
from .policy import PolicyStore
from .registry import ToolDefinition, ToolRegistry, build_default_registry
from .tools import DemoData

__all__ = [
    "PolicyStore",
    "ToolRegistry",
    "ToolDefinition",
    "build_default_registry",
    "DemoData",
    "AuditStore",
    "ApprovalStore",
    "GovernedAgent",
    "FakeLLM",
]

__version__ = "0.1.0"
