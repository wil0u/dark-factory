"""`dark-factory mcp`: the factory's tickets and runs as an MCP server over stdio.

Clients: Claude Code or Claude Desktop on the workstation, and agents during a run when the
server is declared in their profile. It reads the local journal (read-only SQLite connection)
beside the running app, so it never changes a decision, a run or the tracker.

The protocol subset is small (initialize, ping, tools/list, tools/call): it is spoken here
directly, as newline-delimited JSON-RPC 2.0, rather than through an SDK.
"""

from __future__ import annotations

import json
import sqlite3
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
    "journal: the tickets it tracks, their status, their implementation plans, and the runs "
    "(executions) of agents on them. "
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


class PlanRef(Arguments):
    ticket: str | None = Field(
        default=None, description="Ticket ID or identifier: its validated plan, else its latest one"
    )
    plan_id: str | None = Field(default=None, description="A plan ID, as get_ticket gives it")
    version: int | None = Field(default=None, ge=1, description="A version number; default: see ticket")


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
            "plans": [plan_summary(plan) for plan in self.plans_of(item["id"])],
            "runs": [run_summary(run) for run in runs],
        }

    def plans_of(self, issue_id: str) -> list[dict]:
        try:
            return self.store.find("plans", "issue_id", [issue_id])
        except sqlite3.OperationalError:
            return []  # A journal written before plans existed.

    def get_plan(self, args: PlanRef) -> dict:
        if bool(args.ticket) == bool(args.plan_id):
            raise ToolError("Give either ticket or plan_id")
        if args.plan_id:
            try:
                plan = self.store.get("plans", args.plan_id)
            except sqlite3.OperationalError:
                plan = None
            item = plan and self.store.get("issues", plan["issue_id"])
            if not plan or not item or not item.get("visible", True):
                raise ToolError(f"Unknown plan: {args.plan_id}")
        else:
            item = self.find_ticket(args.ticket)
            plans = self.plans_of(item["id"])
            plan = next((p for p in plans if p["status"] == "validated"), plans[0] if plans else None)
            if not plan:
                raise ToolError(f"Ticket {args.ticket} has no plan")
        versions = plan.get("versions", [])
        number = (
            args.version or plan.get("validated_version") or (versions[-1]["number"] if versions else None)
        )
        version = next((v for v in versions if v["number"] == number), None)
        if args.version and not version:
            raise ToolError(f"Plan {plan['id']} has no version {args.version}")
        return {
            **plan_summary(plan),
            "ticket": (item.get("issue") or {}).get("identifier"),
            "error": plan.get("error"),
            "version": number,
            "author": version and version.get("author"),
            "content": version and version.get("content"),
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


def plan_summary(plan: dict) -> dict:
    return {
        "plan_id": plan["id"],
        "status": plan.get("status"),
        "versions": len(plan.get("versions", [])),
        "validated_version": plan.get("validated_version"),
        "updated_at": plan.get("updated_at"),
    }


def run_summary(run: dict) -> dict:
    return {
        "run_id": run["id"],
        "plan_id": run.get("plan_id"),
        "plan_version": run.get("plan_version"),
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
    "get_plan": (
        PlanRef,
        "Read an implementation plan (Markdown) of a ticket: by default its validated version, which "
        "a run implements, else the latest draft. Also tells whether it is validated or obsolete.",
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
