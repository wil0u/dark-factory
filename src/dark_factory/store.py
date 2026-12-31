from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .domain import Settings, now

# Activity entries kept per run, as when they were stored inside the run itself.
RUN_EVENT_LIMIT = 250

# Fields looked up often enough to be indexed (see Store.find), per table.
INDEXES = {
    "runs": {"id", "status", "issue_id", "workspace_key"},
    "plans": {"id", "status", "issue_id"},
}
TABLES = {"issues", "runs", "plans"}


class Store:
    """Local operator journal. Only the orchestrator writes issue/run decisions."""

    def __init__(self, directory: Path, *, readonly: bool = False):
        self.directory = directory
        if readonly:
            # Readers beside the app (the MCP server) never create, migrate or write the journal.
            path = (directory / "factory.sqlite").resolve()
            if not path.exists():
                raise FileNotFoundError(path)
            self.db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, check_same_thread=False)
            return
        directory.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / "factory.sqlite", check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS issues (id TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS step_runs (
                run_id TEXT NOT NULL, step_id TEXT NOT NULL, value TEXT NOT NULL,
                PRIMARY KEY (run_id, step_id));
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS run_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, at TEXT NOT NULL,
                value TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS run_events_run_id ON run_events (run_id, id);
            CREATE INDEX IF NOT EXISTS runs_status ON runs (json_extract(value, '$.status'));
            CREATE INDEX IF NOT EXISTS runs_issue_id ON runs (json_extract(value, '$.issue_id'));
            CREATE INDEX IF NOT EXISTS runs_workspace_key ON runs (json_extract(value, '$.workspace_key'));
            CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS plans_issue_id ON plans (json_extract(value, '$.issue_id'));
            CREATE INDEX IF NOT EXISTS plans_status ON plans (json_extract(value, '$.status'));
            CREATE TABLE IF NOT EXISTS consumed_tags (
                source_id TEXT NOT NULL, issue_id TEXT NOT NULL, tag TEXT NOT NULL, run_id TEXT NOT NULL,
                PRIMARY KEY (source_id, issue_id, tag));
            CREATE INDEX IF NOT EXISTS consumed_tags_run_id ON consumed_tags (run_id);
        """)
        if not self.db.execute("SELECT 1 FROM metadata WHERE key='consumed_tags_migrated'").fetchone():
            for run in self.all("runs"):
                if run.get("trigger") == "auto" and run.get("trigger_label"):
                    self.db.execute(
                        "INSERT OR IGNORE INTO consumed_tags VALUES (?,?,?,?)",
                        (run["source_id"], run["issue_id"], run["trigger_label"], run["id"]),
                    )
            self.db.execute("INSERT INTO metadata VALUES ('consumed_tags_migrated','true')")
        self.db.commit()

    def consumed_tags(self, source_id: str, issue_id: str) -> set[str]:
        return {
            row[0]
            for row in self.db.execute(
                "SELECT tag FROM consumed_tags WHERE source_id=? AND issue_id=?", (source_id, issue_id)
            )
        }

    def claimed_tags(self, run_id: str) -> set[str]:
        return {row[0] for row in self.db.execute("SELECT tag FROM consumed_tags WHERE run_id=?", (run_id,))}

    def complete_tag_cleanup(self, run: dict):
        with self.db:
            self.db.execute("UPDATE runs SET value=? WHERE id=?", (json.dumps(run), run["id"]))
            self.db.execute("DELETE FROM consumed_tags WHERE run_id=?", (run["id"],))

    def confirm_tag_absence(self, source_id: str, issue_id: str, labels: list[str]):
        present = {label.strip().lower() for label in labels}
        for tag in self.consumed_tags(source_id, issue_id) - present:
            self.db.execute(
                "DELETE FROM consumed_tags WHERE source_id=? AND issue_id=? AND tag=?",
                (source_id, issue_id, tag),
            )
        self.db.commit()

    def queue_run(self, run: dict, item: dict):
        """The claim, queued run and ticket decision commit together, or all roll back."""
        with self.db:
            for tag in run.get("trigger_labels", []):
                self.db.execute(
                    "INSERT INTO consumed_tags VALUES (?,?,?,?)",
                    (run["source_id"], run["issue_id"], tag, run["id"]),
                )
            self.db.execute("INSERT INTO runs VALUES (?,?)", (run["id"], json.dumps(run)))
            self.db.execute("INSERT OR REPLACE INTO issues VALUES (?,?)", (item["id"], json.dumps(item)))

    def settings(self) -> Settings:
        row = self.db.execute("SELECT value FROM metadata WHERE key='settings'").fetchone()
        return Settings.model_validate_json(row[0]) if row else Settings()

    def save_settings(self, settings: Settings):
        self.db.execute(
            "INSERT OR REPLACE INTO metadata VALUES ('settings',?)", (settings.model_dump_json(),)
        )
        self.db.commit()

    def layout(self) -> dict:
        """The desktop webview has a private session and a new origin on every launch."""
        row = self.db.execute("SELECT value FROM metadata WHERE key='layout'").fetchone()
        return json.loads(row[0]) if row else {}

    def update_layout(self, changes: dict) -> dict:
        layout = self.layout() | changes
        self.db.execute("INSERT OR REPLACE INTO metadata VALUES ('layout',?)", (json.dumps(layout),))
        self.db.commit()
        return layout

    def secret_names(self) -> list[str]:
        """Names of the secrets saved through the app: the vault cannot list them itself."""
        row = self.db.execute("SELECT value FROM metadata WHERE key='secret_names'").fetchone()
        return json.loads(row[0]) if row else []

    def add_secret_name(self, name: str):
        names = sorted({*self.secret_names(), name})
        self.db.execute("INSERT OR REPLACE INTO metadata VALUES ('secret_names',?)", (json.dumps(names),))
        self.db.commit()

    def agent_models(self, profile_id: str) -> dict | None:
        """Models an agent announced over ACP, as last discovered."""
        row = self.db.execute("SELECT value FROM metadata WHERE key=?", ("models:" + profile_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_agent_models(self, profile_id: str, value: dict):
        self.db.execute(
            "INSERT OR REPLACE INTO metadata VALUES (?,?)", ("models:" + profile_id, json.dumps(value))
        )
        self.db.commit()

    def put(self, table: str, key: str, value: dict):
        assert table in TABLES
        self.db.execute(f"INSERT OR REPLACE INTO {table} VALUES (?,?)", (key, json.dumps(value)))
        self.db.commit()

    def get(self, table: str, key: str) -> dict | None:
        assert table in TABLES
        row = self.db.execute(f"SELECT value FROM {table} WHERE id=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def all(self, table: str) -> list[dict]:
        assert table in TABLES
        return [
            json.loads(row[0]) for row in self.db.execute(f"SELECT value FROM {table} ORDER BY rowid DESC")
        ]

    def find(self, table: str, field: str, values) -> list[dict]:
        """Rows whose `field` is one of `values`, most recently written first.

        Uses the expression indexes above instead of decoding the whole table.
        """
        assert field in INDEXES.get(table, ())
        values = list(values)
        if not values:
            return []
        column = "id" if field == "id" else f"json_extract(value, '$.{field}')"
        marks = ",".join("?" * len(values))
        return [
            json.loads(row[0])
            for row in self.db.execute(
                f"SELECT value FROM {table} WHERE {column} IN ({marks}) ORDER BY rowid DESC", values
            )
        ]

    def token_totals(self) -> dict[str, int]:
        """Token usage summed over every run, computed by SQLite without loading the runs."""
        keys = ["input_tokens", "output_tokens", "total_tokens"]
        sums = ",".join(f"COALESCE(SUM(json_extract(value, '$.tokens.{key}')), 0)" for key in keys)
        return dict(zip(keys, self.db.execute(f"SELECT {sums} FROM runs").fetchone(), strict=True))

    def add_run_event(self, run_id: str, event: dict):
        """Append to a run's activity without rewriting the run; keep its last RUN_EVENT_LIMIT entries.

        Kept apart from the `events` table: that one is the global SSE feed, trimmed across all runs.
        """
        self.db.execute(
            "INSERT INTO run_events(run_id,at,value) VALUES (?,?,?)", (run_id, now(), json.dumps(event))
        )
        self.db.execute(
            """DELETE FROM run_events WHERE run_id=? AND id <= (
                SELECT id FROM run_events WHERE run_id=? ORDER BY id DESC LIMIT 1 OFFSET ?)""",
            (run_id, run_id, RUN_EVENT_LIMIT),
        )
        self.db.commit()

    def run_events(self, run_id: str) -> list[dict]:
        return [
            {"at": at, **json.loads(value)}
            for at, value in self.db.execute(
                "SELECT at,value FROM run_events WHERE run_id=? ORDER BY id", (run_id,)
            )
        ]

    def save_step(self, run_id, step):
        with self.db:
            self.db.execute(
                """INSERT INTO step_runs VALUES (?,?,?)
                   ON CONFLICT(run_id,step_id) DO UPDATE SET value=excluded.value""",
                (run_id, step["step_id"], json.dumps(step)),
            )

    def interrupt_steps(self, run_id):
        for step in self.steps(run_id):
            if step["status"] in {"running", "pending", "waiting_approval", "waiting_capacity"}:
                step["approval_id"] = None
                step.update(status="interrupted", error="Host restarted")
                self.save_step(run_id, step)

    def steps(self, run_id):
        return [
            json.loads(row[0])
            for row in self.db.execute("SELECT value FROM step_runs WHERE run_id=? ORDER BY rowid", (run_id,))
        ]

    def run_with_events(self, run_id: str) -> dict | None:
        """A run as the API serves it, with its activity under `events`.

        Runs written before the run_events table keep their activity inside the run.
        """
        run = self.get("runs", run_id)
        if run is not None:
            if run.get("workflow_id"):
                run["steps"] = self.steps(run_id)
            run["events"] = (run.get("events", []) + self.run_events(run_id))[-RUN_EVENT_LIMIT:]
        return run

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
