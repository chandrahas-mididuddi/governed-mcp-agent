"""Audit log: every tool call is written to SQLite, allowed or not.

One row per call attempt, with the tool, the caller's role, the inputs,
the outcome (allowed / denied / pending_approval / approved / rejected
/ error), the approval id when one applies, and a UTC timestamp.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Optional


class AuditStore:
    def __init__(self, db_path: str = "audit.db") -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    caller_role TEXT NOT NULL,
                    caller TEXT NOT NULL,
                    inputs_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    approval_id TEXT,
                    detail TEXT
                )
                """
            )
            self._conn.commit()

    def log(
        self,
        *,
        tool: str,
        caller_role: str,
        caller: str,
        inputs: dict[str, Any],
        status: str,
        approval_id: Optional[str] = None,
        detail: str = "",
    ) -> int:
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO audit_log
                    (timestamp, tool, caller_role, caller, inputs_json,
                     status, approval_id, detail)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now(timezone.utc).isoformat(),
                    tool,
                    caller_role,
                    caller,
                    json.dumps(inputs, sort_keys=True, default=str),
                    status,
                    approval_id,
                    detail,
                ),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def list_entries(
        self,
        *,
        limit: int = 100,
        role: Optional[str] = None,
        tool: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM audit_log WHERE 1=1"
        params: list[Any] = []
        if role is not None:
            query += " AND caller_role = ?"
            params.append(role)
        if tool is not None:
            query += " AND tool = ?"
            params.append(tool)
        if status is not None:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def get(self, entry_id: int) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM audit_log WHERE id = ?", (entry_id,)
            ).fetchone()
        return self._row_to_dict(row) if row is not None else None

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        entry = dict(row)
        entry["inputs"] = json.loads(entry.pop("inputs_json"))
        return entry
