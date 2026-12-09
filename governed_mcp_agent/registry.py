"""MCP tool registry.

Each tool is registered with its real MCP tool definition (from the
Python MCP SDK's ``mcp.types.Tool``), its Pydantic input/output models
and its handler. ``execute()`` validates the inputs, runs the handler,
validates the outputs, and returns a plain dict. Permission checks and
approval checks live in the agent, not here, so there is exactly one
place where a call can be authorised: the agent loop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from mcp.types import Tool as MCPTool
from pydantic import BaseModel

from . import tools as demo_tools
from .models import (
    FetchRecordInput,
    FetchRecordOutput,
    SearchDocumentsInput,
    SearchDocumentsOutput,
    UpdateRecordInput,
    UpdateRecordOutput,
)
from .tools import DemoData


@dataclass
class ToolDefinition:
    name: str
    description: str
    risky: bool
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    handler: Callable[..., BaseModel]

    def to_mcp_tool(self) -> MCPTool:
        """The MCP tool definition for this tool."""
        return MCPTool(
            name=self.name,
            description=self.description,
            inputSchema=self.input_model.model_json_schema(),
        )


@dataclass
class ToolRegistry:
    data: DemoData = field(default_factory=DemoData)
    _tools: dict[str, ToolDefinition] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register(
            ToolDefinition(
                name="search_documents",
                description="Search the Harbor Clinic document store by keyword. Read-only.",
                risky=False,
                input_model=SearchDocumentsInput,
                output_model=SearchDocumentsOutput,
                handler=lambda inputs: demo_tools.search_documents(self.data, inputs),
            )
        )
        self.register(
            ToolDefinition(
                name="fetch_record",
                description="Fetch one clinic record by id (for example REC-001). Read-only.",
                risky=False,
                input_model=FetchRecordInput,
                output_model=FetchRecordOutput,
                handler=lambda inputs: demo_tools.fetch_record(self.data, inputs),
            )
        )
        self.register(
            ToolDefinition(
                name="update_record",
                description="Update one field (status, owner or notes) of one clinic "
                "record. Risky: needs an allowed role and a human approval.",
                risky=True,
                input_model=UpdateRecordInput,
                output_model=UpdateRecordOutput,
                handler=lambda inputs: demo_tools.update_record(self.data, inputs),
            )
        )

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDefinition:
        try:
            return self._tools[name]
        except KeyError:
            raise KeyError(f"unknown tool: {name}") from None

    def list_tools(self) -> list[ToolDefinition]:
        return [self._tools[name] for name in sorted(self._tools)]

    def to_mcp_tools(self) -> list[MCPTool]:
        return [tool.to_mcp_tool() for tool in self.list_tools()]

    def execute(self, name: str, raw_inputs: dict[str, Any]) -> dict[str, Any]:
        """Validate inputs, run the handler, validate outputs."""
        tool = self.get(name)
        inputs = tool.input_model.model_validate(raw_inputs)
        output = tool.handler(inputs)
        validated = tool.output_model.model_validate(output)
        return validated.model_dump()


def build_default_registry() -> ToolRegistry:
    return ToolRegistry()
