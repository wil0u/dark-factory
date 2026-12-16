"""`dark-factory mcp`: read-only MCP server over the local journal (lot 4, second part)."""

import json
import subprocess
import sys

from dark_factory.mcp_server import FactoryTools, Server
from dark_factory.store import Store


def issue(id, identifier, title, *, status="detected", visible=True, labels=(), run_id=None):
    return {
        "id": id,
        "source_id": "api",
        "source_ids": ["api"],
        "status": status,
        "run_id": run_id,
        "visible": visible,
        "eligible": True,
        "issue": {
            "id": id,
            "identifier": identifier,
            "title": title,
            "state": "open",
            "description": "Details of " + title,
            "labels": list(labels),
            "url": "https://example.test/" + identifier,
        },
    }


def journal(tmp_path):
    store = Store(tmp_path)
    store.put(
        "issues", "1", issue("1", "#1", "Fix login", status="awaiting_review", labels=["bug"], run_id="r1")
    )
    store.put("issues", "2", issue("2", "#2", "Add export"))
    store.put("issues", "3", issue("3", "#3", "Someone else's", visible=False, run_id="r3"))
    store.put(
        "runs",
        "r1",
        {
            "id": "r1",
            "issue_id": "1",
            "status": "awaiting_review",
            "attempt": 0,
            "turn_count": 2,
            "final_message": "Fixed the redirect.",
            "validations": [{"command": ["pytest"], "exit_code": 0}],
            "artifacts": {"files": "src/login.py\ntests/test_login.py\n"},
            "error": None,
        },
    )
    store.add_run_event(
        "r1", {"event": "agent_update", "data": {"sessionUpdate": "tool_call", "title": "Edit"}}
    )
    store.put("runs", "r3", {"id": "r3", "issue_id": "3", "status": "completed"})
    version = {"author": "agent", "comment": "", "created_at": "2026-01-01T00:00:00Z"}
    store.put(
        "plans",
        "p1",
        {
            "id": "p1",
            "issue_id": "1",
            "status": "validated",
            "validated_version": 1,
            "versions": [
                {**version, "number": 1, "content": "1. Fix the redirect"},
                {
                    **version,
                    "number": 2,
                    "content": "1. Fix the redirect\n2. Add a test",
                    "author": "operator",
                },
            ],
        },
    )
    store.put("plans", "p3", {"id": "p3", "issue_id": "3", "status": "draft", "versions": []})
    store.close()


def call(server, name, arguments=None, ident=1):
    return server.handle(
        {
            "jsonrpc": "2.0",
            "id": ident,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
    )["result"]


def test_tools_read_tickets_and_runs(tmp_path):
    journal(tmp_path)
    tools = FactoryTools(tmp_path)
    server = Server(tools)
    try:
        listed = call(server, "list_tickets")["structuredContent"]
        assert [t["identifier"] for t in listed["tickets"]] == ["#2", "#1"]
        assert listed["total"] == 2
        assert call(server, "list_tickets", {"status": "awaiting_review"})["structuredContent"]["total"] == 1
        assert call(server, "list_tickets", {"query": "BUG"})["structuredContent"]["tickets"][0]["id"] == "1"

        ticket = call(server, "get_ticket", {"ticket": "#1"})["structuredContent"]
        assert ticket["description"] == "Details of Fix login"
        assert [r["run_id"] for r in ticket["runs"]] == ["r1"]

        run = call(server, "get_run", {"run_id": "r1"})
        assert not run["isError"]
        value = run["structuredContent"]
        assert value["final_message"] == "Fixed the redirect."
        assert value["files"] == ["src/login.py", "tests/test_login.py"]
        assert value["activity"][0]["title"] == "Edit"
        assert json.loads(run["content"][0]["text"]) == value
    finally:
        tools.close()


def test_get_plan_reads_the_validated_version_by_default(tmp_path):
    journal(tmp_path)
    tools = FactoryTools(tmp_path)
    server = Server(tools)
    try:
        assert (
            call(server, "get_ticket", {"ticket": "#1"})["structuredContent"]["plans"][0]["plan_id"] == "p1"
        )
        plan = call(server, "get_plan", {"ticket": "#1"})["structuredContent"]
        assert (plan["status"], plan["version"], plan["content"]) == ("validated", 1, "1. Fix the redirect")
        latest = call(server, "get_plan", {"plan_id": "p1", "version": 2})["structuredContent"]
        assert latest["author"] == "operator" and latest["content"].endswith("Add a test")
        assert call(server, "get_plan", {"plan_id": "p1", "version": 9})["isError"]
        assert call(server, "get_plan", {"ticket": "#2"})["isError"]  # No plan.
        assert call(server, "get_plan", {"plan_id": "p3"})["isError"]  # Hidden ticket.
        assert call(server, "get_plan", {})["isError"]
    finally:
        tools.close()


def test_journal_from_before_plans_still_serves_tickets(tmp_path):
    journal(tmp_path)
    import sqlite3

    db = sqlite3.connect(tmp_path / "factory.sqlite")
    db.execute("DROP TABLE plans")
    db.commit()
    db.close()
    server = Server(FactoryTools(tmp_path))
    assert call(server, "get_ticket", {"ticket": "#1"})["structuredContent"]["plans"] == []
    assert call(server, "get_plan", {"ticket": "#1"})["isError"]


def test_hidden_tickets_bad_arguments_and_missing_data_are_tool_errors(tmp_path):
    journal(tmp_path)
    server = Server(FactoryTools(tmp_path))
    assert call(server, "get_ticket", {"ticket": "#3"})["isError"]
    assert call(server, "get_run", {"run_id": "r3"})["isError"]
    assert "Invalid arguments" in call(server, "list_tickets", {"limit": 0})["content"][0]["text"]
    assert call(server, "list_tickets", {"unexpected": 1})["isError"]
    missing = call(Server(FactoryTools(tmp_path / "nowhere")), "list_tickets")
    assert missing["isError"] and "No Dark Factory data" in missing["content"][0]["text"]
    assert not (tmp_path / "nowhere").exists()


def test_protocol_messages(tmp_path):
    server = Server(FactoryTools(tmp_path))
    init = server.handle(
        {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}
    )["result"]
    assert init["protocolVersion"] == "2025-03-26"
    assert init["capabilities"] == {"tools": {"listChanged": False}}
    old = server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999"}}
    )
    assert old["result"]["protocolVersion"] == "2025-06-18"
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert server.handle({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"] == {}
    tools = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})["result"]["tools"]
    assert {t["name"] for t in tools} == {"list_tickets", "get_ticket", "get_plan", "get_run"}
    assert all(t["annotations"]["readOnlyHint"] for t in tools)
    assert server.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})["error"]["code"] == -32601
    unknown = server.handle(
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "create_ticket"}}
    )
    assert unknown["error"]["code"] == -32602


def test_cli_speaks_mcp_on_stdio_without_writing_the_journal(tmp_path):
    journal(tmp_path)
    before = (tmp_path / "factory.sqlite").read_bytes()
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        "not json",
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "get_ticket", "arguments": {"ticket": "1"}},
        },
    ]
    stdin = "\n".join(m if isinstance(m, str) else json.dumps(m) for m in messages) + "\n"
    done = subprocess.run(
        [sys.executable, "-m", "dark_factory", "mcp", "--data-dir", str(tmp_path)],
        input=stdin.encode(),
        capture_output=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    responses = [json.loads(line) for line in done.stdout.splitlines()]
    assert [r.get("id") for r in responses] == [1, None, 2]
    assert responses[0]["result"]["serverInfo"]["name"] == "dark-factory"
    assert responses[1]["error"]["code"] == -32700
    assert responses[2]["result"]["structuredContent"]["identifier"] == "#1"
    assert (tmp_path / "factory.sqlite").read_bytes() == before
    assert not (tmp_path / "factory.log").exists()
