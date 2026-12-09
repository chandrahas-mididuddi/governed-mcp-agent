"""Human-in-the-loop approval queue, stored in SQLite.

A risky tool call creates an approval request in state "pending".
A human approves or rejects it through the API. An approved request
can be executed exactly once; executing it a second time is refused.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional


class ApprovalStore:
    def __init__(self, db_path: str = "audit.db") -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    caller_role TEXT NOT NULL,
                    caller TEXT NOT NULL,
                    inputs_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    decided_by TEXT,
                    note TEXT,
                    executed INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self._conn.commit()

    def create(
        self,
        *,
        tool: str,
        caller_role: str,
        caller: str,
        inputs: dict[str, Any],
    ) -> dict[str, Any]:
        approval_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO approvals
                    (id, created_at, tool, caller_role, caller,
                     inputs_json, status)
                VALUES (?, ?, ?, ?, ?, ?, 'pending')
                """,
                (
                    approval_id,
                    datetime.now(timezone.utc).isoformat(),
                    tool,
                    caller_role,
                    caller,
                    json.dumps(inputs, sort_keys=True, default=str),
                ),
            )
            self._conn.commit()
        record = self.get(approval_id)
        assert record is not None
        return record

    def get(self, approval_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def list_pending(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM approvals WHERE status = 'pending' "
                "ORDER BY created_at ASC"
            ).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def decide(
        self, approval_id: str, *, approved: bool, decided_by: str, note: str = ""
    ) -> Optional[dict[str, Any]]:
        record = self.get(approval_id)
        if record is None:
            return None
        if record["status"] != "pending":
            raise ValueError(
                f"approval {approval_id} is already {record['status']}; "
                "only a pending request can be decided"
            )
        with self._lock:
            self._conn.execute(
                "UPDATE approvals SET status = ?, decided_by = ?, note = ? "
                "WHERE id = ?",
                ("approved" if approved else "rejected", decided_by, note, approval_id),
            )
            self._conn.commit()
        return self.get(approval_id)

    def mark_executed(self, approval_id: str) -> Optional[dict[str, Any]]:
        record = self.get(approval_id)
        if record is None:
            return None
        if record["executed"]:
            raise ValueError(f"approval {approval_id} has already been executed")
        with self._lock:
            self._conn.execute(
                "UPDATE approvals SET executed = 1 WHERE id = ?", (approval_id,)
            )
            self._conn.commit()
        return self.get(approval_id)

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        record = dict(row)
        record["inputs"] = json.loads(record.pop("inputs_json"))
        record["executed"] = bool(record["executed"])
        return record
