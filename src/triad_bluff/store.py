"""Small SQLite persistence layer for accepted attempts and immutable traces."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self.db = sqlite3.connect(str(path))
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS attempts (id TEXT PRIMARY KEY, status TEXT NOT NULL, result_json TEXT, trace_path TEXT)")
        self.db.commit()

    def record_attempt(self, attempt_id: str, status: str = "running") -> None:
        self.db.execute("INSERT OR REPLACE INTO attempts(id,status,result_json,trace_path) VALUES(?,?,COALESCE((SELECT result_json FROM attempts WHERE id=?),NULL),COALESCE((SELECT trace_path FROM attempts WHERE id=?),NULL))", (attempt_id, status, attempt_id, attempt_id))
        self.db.commit()

    def accept_result(self, attempt_id: str, result: dict[str, Any], trace_path: str) -> None:
        cursor = self.db.execute("UPDATE attempts SET status='accepted', result_json=?, trace_path=? WHERE id=?", (json.dumps(result, sort_keys=True), trace_path, attempt_id))
        if cursor.rowcount == 0:
            raise KeyError(attempt_id)
        self.db.commit()

    def get(self, attempt_id: str) -> dict[str, Any] | None:
        row = self.db.execute("SELECT id,status,result_json,trace_path FROM attempts WHERE id=?", (attempt_id,)).fetchone()
        if row is None:
            return None
        return {"id": row[0], "status": row[1], "result": json.loads(row[2]) if row[2] else None, "trace_path": row[3]}
