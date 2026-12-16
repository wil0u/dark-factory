"""`dark-factory mcp`: the factory's tickets and runs as an MCP server over stdio.

Clients: Claude Code or Claude Desktop on the workstation, and agents during a run when the
server is declared in their profile. It reads the local journal (read-only SQLite connection)
beside the running app, so it never changes a decision, a run or the tracker.

The protocol subset is small (initialize, ping, tools/list, tools/call): it is spoken here
directly, as newline-delimited JSON-RPC 2.0, rather than through an SDK.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, BinaryIO, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .domain import ISSUE_STATUSES
from .store import Store

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "dark-factory", "title": "Dark Factory", "version": "0.1.0"}
INSTRUCTIONS = (
    "Dark Factory runs coding agents on tickets a person approved. These tools read its local "
    "journal: the tickets it tracks, their status, and the runs (executions) of agents on them. "
    "They change nothing."
)
# Activity entries returned with a run: the last ones tell where it stopped.
RUN_EVENT_TAIL = 40
FINAL_MESSAGE_LIMIT = 20000


class ToolError(Exception):
    """A failure reported to the model as a tool result, not as a protocol error."""


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListTickets(Arguments):
    status: str | None = Field(
        default=None, description="Only tickets in this status: " + ", ".join(sorted(ISSUE_STATUSES))
    )
    source: str | None = Field(default=None, description="Only tickets of this source ID")
    query: str | None = Field(default=None, description="Text searched in the identifier, title and labels")
    limit: int = Field(default=50, ge=1, le=500)


class TicketRef(Arguments):
    ticket: str = Field(min_length=1, description="Ticket ID or identifier, as list_tickets gives it")


class RunRef(Arguments):
    run_id: str = Field(min_length=1, description="Run ID, as get_ticket gives it")


class FactoryTools:
    def __init__(self, directory: Path):
        self.directory = directory
        self._store: Store | None = None

    @property
    def store(self) -> Store:
        if self._store is None:
            try:
                self._store = Store(self.directory, readonly=True)
            except (FileNotFoundError, OSError) as exc:
                raise ToolError(
                    f"No Dark Factory data in {self.directory}: start the app once, or pass --data-dir"
                ) from exc
        return self._store

    def close(self):
        if self._store:
            self._store.close()

    def tickets(self) -> list[dict]:
        # As in the app: tickets assigned to someone else are not shown.
        return [item for item in self.store.all("issues") if item.get("visible", True)]

    def list_tickets(self, args: ListTickets) -> dict:
        query = (args.query or "").strip().lower()
        found = []
        for item in self.tickets():
            issue = item.get("issue") or {}
            if args.status and item.get("status") != args.status:
                continue
            if args.source and args.source not in item.get("source_ids", [item.get("source_id")]):
                continue
            text = " ".join([issue.get("identifier", ""), issue.get("title", ""), *issue.get("labels", [])])
            if query and query not in text.lower():
                continue
            found.append(ticket_summary(item))
        return {"tickets": found[: args.limit], "total": len(found)}

    def find_ticket(self, ref: str) -> dict:
        item = self.store.get("issues", ref)
        if item and item.get("visible", True):
            return item
        wanted = ref.strip().lower()
        for item in self.tickets():
            if (item.get("issue") or {}).get("identifier", "").lower() in {wanted, wanted.lstrip("#")}:
                return item
        raise ToolError(f"Unknown ticket: {ref}")

    def get_ticket(self, args: TicketRef) -> dict:
        item = self.find_ticket(args.ticket)
        issue = item.get("issue") or {}
        runs = self.store.find("runs", "issue_id", [item["id"]])
        return {
            **ticket_summary(item),
            "description": issue.get("description"),
            "blocked_by": issue.get("blocked_by", []),
            "eligible": item.get("eligible"),
            "runs": [run_summary(run) for run in runs],
        }

    def get_run(self, args: RunRef) -> dict:
        run = self.store.run_with_events(args.run_id)
        if run is None:
            raise ToolError(f"Unknown run: {args.run_id}")
        item = self.store.get("issues", run["issue_id"]) or {}
        if not item.get("visible", True):
            raise ToolError(f"Unknown run: {args.run_id}")
        return {
            **run_summary(run),
            "ticket": (item.get("issue") or {}).get("identifier"),
            "error": run.get("error"),
            "correction": run.get("correction") or None,
            "final_message": (run.get("final_message") or "")[-FINAL_MESSAGE_LIMIT:],
            "validations": run.get("validations", []),
            "files": changed_files(run),
            "activity": [activity(event) for event in run.get("events", [])[-RUN_EVENT_TAIL:]],
        }


def ticket_summary(item: dict) -> dict:
    issue = item.get("issue") or {}
    return {
        "id": item["id"],
        "identifier": issue.get("identifier"),
        "title": issue.get("title"),
        "state": issue.get("state"),
        "status": item.get("status"),
        "source": item.get("source_id"),
        "labels": issue.get("labels", []),
        "url": issue.get("url"),
        "run_id": item.get("run_id"),
    }


def run_summary(run: dict) -> dict:
    return {
        "run_id": run["id"],
        "status": run.get("status"),
        "attempt": run.get("attempt"),
        "approved_at": run.get("approved_at"),
        "started_at": run.get("started_at"),
        "finished_at": run.get("finished_at"),
        "turns": run.get("turn_count"),
        "tokens": run.get("tokens"),
    }


def changed_files(run: dict) -> list[str]:
    files = (run.get("artifacts") or {}).get("files") or []
    return [name for name in files.splitlines() if name.strip()] if isinstance(files, str) else files


def activity(event: dict) -> dict:
    """An activity entry without the agent's raw payload: what happened, not every byte of it."""
    entry = {"at": event.get("at"), "event": event.get("event")}
    data = event.get("data") or {}
    for key in ("sessionUpdate", "title", "status", "kind"):
        if data.get(key):
            entry[key] = data[key]
    if event.get("error"):
        entry["error"] = event["error"]
    return entry


READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
TOOLS = {
    "list_tickets": (
        ListTickets,
        "List the tickets Dark Factory tracks, with their status (detected, queued, running, "
        "awaiting_review...) and their current run.",
    ),
    "get_ticket": (
        TicketRef,
        "Read one ticket: its description, labels, blockers and every run of an agent on it.",
    ),
    "get_run": (
        RunRef,
        "Read one run: status, error, the agent's final report, validation results, changed files "
        "and the last activity entries.",
    ),
}


def tool_list() -> list[dict]:
    return [
        {
            "name": name,
            "description": description,
            "inputSchema": model.model_json_schema(),
            "annotations": READ_ONLY,
        }
        for name, (model, description) in TOOLS.items()
    ]


class Server:
    def __init__(self, tools: FactoryTools):
        self.tools = tools

    def handle(self, message: Any) -> dict | None:
        """The response to one JSON-RPC message, or None for a notification."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or "method" not in message:
            return error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid request")
        if "id" not in message:
            return None  # notifications/initialized, notifications/cancelled...
        method, params, ident = message["method"], message.get("params") or {}, message["id"]
        if method == "initialize":
            requested = params.get("protocolVersion")
            return result(
                ident,
                {
                    "protocolVersion": requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                    "instructions": INSTRUCTIONS,
                },
            )
        if method == "ping":
            return result(ident, {})
        if method == "tools/list":
            return result(ident, {"tools": tool_list()})
        if method == "tools/call":
            name = params.get("name")
            if name not in TOOLS:
                return error(ident, -32602, f"Unknown tool: {name}")
            return result(ident, self.call(name, params.get("arguments") or {}))
        return error(ident, -32601, f"Method not found: {method}")

    def call(self, name: str, arguments: dict) -> dict:
        model, _description = TOOLS[name]
        try:
            value = getattr(self.tools, name)(model.model_validate(arguments))
        except ValidationError as exc:
            return tool_error("Invalid arguments: " + "; ".join(e["msg"] for e in exc.errors()))
        except ToolError as exc:
            return tool_error(str(exc))
        return {
            "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, indent=1)}],
            "structuredContent": value,
            "isError": False,
        }

    def serve(self, stdin: BinaryIO, stdout: BinaryIO):
        for line in stdin:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except ValueError:
                responses = [error(None, -32700, "Parse error")]
            else:
                batch = message if isinstance(message, list) else [message]
                responses = [r for r in (self.handle(m) for m in batch) if r is not None]
            for response in responses:
                stdout.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
            stdout.flush()


def result(ident, value: dict) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "result": value}


def error(ident, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def tool_error(message: str) -> dict:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def main(directory: Path, stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> Literal[0]:
    tools = FactoryTools(directory)
    try:
        Server(tools).serve(stdin or sys.stdin.buffer, stdout or sys.stdout.buffer)
    finally:
        tools.close()
    return 0
