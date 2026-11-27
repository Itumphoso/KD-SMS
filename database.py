"""SQLite persistence for conversations and SMS messages."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class Database:
    """Small thread-safe SQLite store for imported and sent messages."""

    def __init__(self, path: str | Path = "kd_sms.db") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(self.path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._initialize()

    def _initialize(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                PRAGMA foreign_keys = ON;
                CREATE TABLE IF NOT EXISTS conversations (
                    phone_number TEXT PRIMARY KEY,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    phone_number TEXT NOT NULL,
                    body TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
                    status TEXT NOT NULL DEFAULT 'received',
                    unique_hash TEXT NOT NULL UNIQUE,
                    FOREIGN KEY (phone_number) REFERENCES conversations(phone_number)
                );
                CREATE INDEX IF NOT EXISTS idx_messages_conversation_time
                    ON messages(phone_number, timestamp);
                """
            )

    @staticmethod
    def _timestamp(value: str | datetime | None) -> str:
        if value is None:
            return datetime.now(timezone.utc).isoformat()
        if isinstance(value, datetime):
            return value.isoformat()
        return str(value)

    @staticmethod
    def _hash(phone_number: str, body: str, timestamp: str, direction: str) -> str:
        payload = "\0".join((phone_number.strip(), body, timestamp, direction))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def add_message(
        self,
        phone_number: str,
        body: str,
        timestamp: str | datetime | None = None,
        direction: str = "in",
        status: str | None = None,
        unique_hash: str | None = None,
    ) -> int | None:
        """Store a message, returning its row ID or None if already imported."""
        if direction not in {"in", "out"}:
            raise ValueError("direction must be 'in' or 'out'")
        phone_number = phone_number.strip()
        if not phone_number:
            raise ValueError("phone_number cannot be empty")
        message_time = self._timestamp(timestamp)
        message_hash = unique_hash or self._hash(phone_number, body, message_time, direction)
        message_status = status or ("received" if direction == "in" else "sent")
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO conversations(phone_number, updated_at) VALUES (?, ?) "
                "ON CONFLICT(phone_number) DO UPDATE SET updated_at = excluded.updated_at",
                (phone_number, message_time),
            )
            cursor = self._connection.execute(
                "INSERT OR IGNORE INTO messages "
                "(phone_number, body, timestamp, direction, status, unique_hash) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (phone_number, body, message_time, direction, message_status, message_hash),
            )
            return cursor.lastrowid if cursor.rowcount else None

    def list_conversations(self, search: str = "") -> list[dict[str, Any]]:
        """Return conversations ordered by latest message, optionally filtered."""
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT c.phone_number, c.updated_at,
                       m.body AS last_body, m.timestamp AS last_timestamp
                FROM conversations c
                LEFT JOIN messages m ON m.id = (
                    SELECT id FROM messages WHERE phone_number = c.phone_number
                    ORDER BY timestamp DESC, id DESC LIMIT 1
                )
                WHERE c.phone_number LIKE ?
                ORDER BY COALESCE(m.timestamp, c.updated_at) DESC
                """,
                (f"%{search}%",),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_messages(self, phone_number: str) -> list[dict[str, Any]]:
        """Return all messages in a conversation, oldest first."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT id, phone_number, body, timestamp, direction, status "
                "FROM messages WHERE phone_number = ? ORDER BY timestamp, id",
                (phone_number,),
            ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        """Close the SQLite connection."""
        with self._lock:
            self._connection.close()
