"""Pydantic models for tool inputs, tool outputs and API payloads.

Every tool input is validated against one of these models before the
tool runs, and every tool output is validated against its output model
before it is returned. Nothing is passed to a tool as a loose dict.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class SearchDocumentsInput(BaseModel):
    """Input for the read-only document search tool."""

    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=10)


class DocumentHit(BaseModel):
    doc_id: str
    title: str
    snippet: str
    score: int


class SearchDocumentsOutput(BaseModel):
    results: list[DocumentHit]
    total: int


class FetchRecordInput(BaseModel):
    """Input for the fetch-a-record tool. IDs look like REC-001."""

    record_id: str = Field(pattern=r"^REC-\d{3}$")


class Record(BaseModel):
    record_id: str
    title: str
    status: Literal["open", "in_progress", "closed"]
    owner: str
    notes: str


class FetchRecordOutput(BaseModel):
    record: Record


class UpdateRecordInput(BaseModel):
    """Input for the risky write tool. Only these fields can change."""

    record_id: str = Field(pattern=r"^REC-\d{3}$")
    field: Literal["status", "owner", "notes"]
    value: str = Field(min_length=1, max_length=500)


class UpdateRecordOutput(BaseModel):
    record: Record
    updated_field: str
    previous_value: str


class AgentRunRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    role: str = Field(default="viewer", min_length=1, max_length=50)
    caller: str = Field(default="demo-user", min_length=1, max_length=100)
    approval_id: Optional[str] = None


class ApprovalDecisionRequest(BaseModel):
    decided_by: str = Field(default="approver", min_length=1, max_length=100)
    note: str = Field(default="", max_length=500)


class ExecuteApprovedRequest(BaseModel):
    approval_id: str = Field(min_length=1)
    caller: str = Field(default="demo-user", min_length=1, max_length=100)
