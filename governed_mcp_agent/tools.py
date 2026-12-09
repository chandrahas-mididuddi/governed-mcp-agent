"""Demo data and the three demo tools.

The data is fictional (a made-up clinic, "Harbor Clinic") and lives in
memory. The tools are plain functions over that data; the registry in
registry.py is what exposes them as MCP-style tools with validated
inputs and outputs.
"""

from __future__ import annotations

from .models import (
    DocumentHit,
    FetchRecordInput,
    FetchRecordOutput,
    Record,
    SearchDocumentsInput,
    SearchDocumentsOutput,
    UpdateRecordInput,
    UpdateRecordOutput,
)


class RecordNotFoundError(ValueError):
    """Raised when a tool asks for a record id that does not exist."""


class DemoData:
    """In-memory documents and records. reset() restores the seed data."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.documents: list[dict[str, str]] = [
            {
                "doc_id": "DOC-001",
                "title": "Intake policy",
                "text": "New patients complete an intake form before their first "
                "visit. Staff verify identity and insurance, then file the "
                "form under the patient's record.",
            },
            {
                "doc_id": "DOC-002",
                "title": "Referral process",
                "text": "Referrals from a primary care doctor are reviewed within "
                "two working days. Urgent referrals are flagged and reviewed "
                "the same day by the on-call clinician.",
            },
            {
                "doc_id": "DOC-003",
                "title": "Appointment scheduling",
                "text": "Appointments can be booked by phone or in person. "
                "Cancellations need 24 hours notice, otherwise the slot is "
                "marked as a missed appointment.",
            },
            {
                "doc_id": "DOC-004",
                "title": "Prescription renewals",
                "text": "Prescription renewals need a clinician review. Routine "
                "renewals are processed within three working days. Controlled "
                "medicines need an in-person visit.",
            },
            {
                "doc_id": "DOC-005",
                "title": "Records retention",
                "text": "Patient records are kept for seven years after the last "
                "visit. Archived records are stored off-site and can be "
                "retrieved within five working days on request.",
            },
            {
                "doc_id": "DOC-006",
                "title": "After-hours care",
                "text": "After-hours calls go to the on-call nurse line. The nurse "
                "triage guide covers fever, breathing difficulty and wound "
                "care, and escalates to urgent care when needed.",
            },
        ]
        self.records: dict[str, Record] = {
            "REC-001": Record(
                record_id="REC-001",
                title="Referral for cardiology review",
                status="open",
                owner="A. Patel",
                notes="Referred by primary care; awaiting specialist slot.",
            ),
            "REC-002": Record(
                record_id="REC-002",
                title="Intake form for new patient",
                status="in_progress",
                owner="J. Okafor",
                notes="Insurance verified; identity check pending.",
            ),
            "REC-003": Record(
                record_id="REC-003",
                title="Prescription renewal request",
                status="open",
                owner="A. Patel",
                notes="Routine renewal, clinician review needed.",
            ),
            "REC-004": Record(
                record_id="REC-004",
                title="Appointment reschedule",
                status="closed",
                owner="M. Chen",
                notes="Moved to next Tuesday; patient confirmed.",
            ),
        }


STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "what", "how", "why",
    "when", "where", "who", "do", "does", "did", "can", "could", "should",
    "i", "me", "my", "we", "you", "it", "its", "in", "on", "at", "of",
    "for", "to", "and", "or", "by", "with", "please", "tell",
}


def search_documents(data: DemoData, inputs: SearchDocumentsInput) -> SearchDocumentsOutput:
    """Read-only keyword search over the demo documents.

    Common words (what, is, the, ...) are ignored for scoring, so a
    question like "What is the intake policy?" matches on "intake"
    and "policy", not on "what" and "is". If the query is only common
    words, all of them are used.
    """
    query_words = [w for w in inputs.query.lower().split() if w]
    content_words = [w for w in query_words if w not in STOPWORDS]
    words = content_words or query_words
    scored: list[DocumentHit] = []
    for doc in data.documents:
        text = f"{doc['title']} {doc['text']}".lower()
        score = sum(text.count(word) for word in words)
        if score > 0:
            snippet = doc["text"][:160]
            scored.append(
                DocumentHit(
                    doc_id=doc["doc_id"],
                    title=doc["title"],
                    snippet=snippet,
                    score=score,
                )
            )
    scored.sort(key=lambda hit: (-hit.score, hit.doc_id))
    top = scored[: inputs.top_k]
    return SearchDocumentsOutput(results=top, total=len(scored))


def fetch_record(data: DemoData, inputs: FetchRecordInput) -> FetchRecordOutput:
    """Fetch one record by id. Read-only."""
    record = data.records.get(inputs.record_id)
    if record is None:
        raise RecordNotFoundError(f"record not found: {inputs.record_id}")
    return FetchRecordOutput(record=record)


def update_record(data: DemoData, inputs: UpdateRecordInput) -> UpdateRecordOutput:
    """Update one field of one record. This is the risky write tool:
    the registry marks it risky, so callers need the right role AND a
    human approval before it runs."""
    record = data.records.get(inputs.record_id)
    if record is None:
        raise RecordNotFoundError(f"record not found: {inputs.record_id}")
    previous = getattr(record, inputs.field)
    if inputs.field == "status" and inputs.value not in (
        "open",
        "in_progress",
        "closed",
    ):
        raise ValueError(
            "status must be one of: open, in_progress, closed "
            f"(got {inputs.value!r})"
        )
    updated = record.model_copy(update={inputs.field: inputs.value})
    data.records[inputs.record_id] = updated
    return UpdateRecordOutput(
        record=updated, updated_field=inputs.field, previous_value=previous
    )
