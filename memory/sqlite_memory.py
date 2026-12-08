import json
import sqlite3
import threading
import time
from pathlib import Path


class SQLiteMemory:
    def __init__(self, database_path="memory/jarvis.sqlite3"):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self):
        with self._lock, self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    station_id TEXT,
                    session_id TEXT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS facts (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    source TEXT,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    station_id TEXT,
                    action TEXT NOT NULL,
                    details TEXT,
                    created_at REAL NOT NULL
                );
            """)

    def add_message(self, role, content, station_id=None, session_id=None):
        if role not in {"user", "assistant", "system"}:
            raise ValueError("unsupported message role")
        if not isinstance(content, str):
            raise TypeError("message content must be a string")
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO conversation_messages(station_id, session_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
                (station_id, session_id, role, content, time.time()),
            )

    def recent_messages(self, limit=20, station_id=None):
        limit = max(1, min(int(limit), 200))
        with self._lock, self._connect() as connection:
            if station_id:
                rows = connection.execute(
                    "SELECT role, content, station_id, session_id, created_at FROM conversation_messages WHERE station_id=? ORDER BY id DESC LIMIT ?",
                    (station_id, limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT role, content, station_id, session_id, created_at FROM conversation_messages ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def set_fact(self, key, value, source=None):
        payload = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO facts(key, value, source, updated_at) VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, source=excluded.source, updated_at=excluded.updated_at",
                (key, payload, source, time.time()),
            )

    def get_fact(self, key):
        with self._lock, self._connect() as connection:
            row = connection.execute("SELECT key, value, source, updated_at FROM facts WHERE key=?", (key,)).fetchone()
        if not row:
            return None
        item = dict(row)
        try:
            item["value"] = json.loads(item["value"])
        except json.JSONDecodeError:
            pass
        return item

    def audit(self, action, station_id=None, details=None):
        if isinstance(details, str):
            payload = details
        elif details is not None:
            try:
                payload = json.dumps(details, ensure_ascii=False)
            except (TypeError, ValueError):
                payload = json.dumps({"error": "details could not be serialized"}, ensure_ascii=False)
        else:
            payload = None
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO audit_log(station_id, action, details, created_at) VALUES (?, ?, ?, ?)",
                (station_id, action, payload, time.time()),
            )

    def migrate_legacy_json(self, json_path):
        path = Path(json_path)
        if not path.exists():
            return 0
        migrated_marker = self.get_fact("legacy_memory_migrated")
        if migrated_marker and migrated_marker["value"] is True:
            return 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0
        if not isinstance(data, dict):
            return 0

        count = 0
        for message in data.get("history", []):
            if isinstance(message, dict):
                role = message.get("role")
                content = message.get("content")
                if role in {"user", "assistant"} and isinstance(content, str):
                    self.add_message(role, content, session_id="legacy")
                    count += 1
        for key in ("language", "auto_language_switch", "activation_mode"):
            if key in data:
                self.set_fact(key, data[key], source="memory.json")
        self.set_fact("legacy_memory_migrated", True, source="memory.json")
        return count

    def audit_entries(self, limit=100):
        limit = max(1, min(int(limit), 500))
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT id, station_id, action, details, created_at FROM audit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        entries = []
        for row in rows:
            item = dict(row)
            if item["details"]:
                try:
                    item["details"] = json.loads(item["details"])
                except (json.JSONDecodeError, TypeError):
                    pass
            entries.append(item)
        return entries
