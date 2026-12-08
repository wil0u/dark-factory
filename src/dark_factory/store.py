from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .domain import Settings, now


class Store:
    """Local operator journal. Only the orchestrator writes issue/run decisions."""

    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = directory
        self.db = sqlite3.connect(directory / "factory.sqlite", check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS issues (id TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, value TEXT NOT NULL);
        """)
        self.db.commit()

    def settings(self) -> Settings:
        row = self.db.execute("SELECT value FROM metadata WHERE key='settings'").fetchone()
        return Settings.model_validate_json(row[0]) if row else Settings()

    def save_settings(self, settings: Settings):
        self.db.execute(
            "INSERT OR REPLACE INTO metadata VALUES ('settings',?)", (settings.model_dump_json(),)
        )
        self.db.commit()

    def put(self, table: str, key: str, value: dict):
        assert table in {"issues", "runs"}
        self.db.execute(f"INSERT OR REPLACE INTO {table} VALUES (?,?)", (key, json.dumps(value)))
        self.db.commit()

    def get(self, table: str, key: str) -> dict | None:
        assert table in {"issues", "runs"}
        row = self.db.execute(f"SELECT value FROM {table} WHERE id=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def all(self, table: str) -> list[dict]:
        assert table in {"issues", "runs"}
        return [
            json.loads(row[0]) for row in self.db.execute(f"SELECT value FROM {table} ORDER BY rowid DESC")
        ]

    def event(self, event: dict) -> int:
        cursor = self.db.execute("INSERT INTO events(at,value) VALUES (?,?)", (now(), json.dumps(event)))
        self.db.execute("DELETE FROM events WHERE id < (SELECT COALESCE(MAX(id),0)-5000 FROM events)")
        self.db.commit()
        return cursor.lastrowid

    def events(self, after: int = 0) -> list[dict]:
        return [
            {"id": row[0], "at": row[1], **json.loads(row[2])}
            for row in self.db.execute(
                "SELECT id,at,value FROM events WHERE id>? ORDER BY id LIMIT 250", (after,)
            )
        ]

    def close(self):
        self.db.close()
