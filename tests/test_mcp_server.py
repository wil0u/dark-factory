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
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "search_logs"}}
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


class FakeTracker:
    can_create = True

    def __init__(self, config):
        self.config, self.created, self.closed, self.user_read = config, [], False, False

    async def current_user(self):
        self.user_read = True
        return {"id": "me"}

    async def create_issue(self, title, description, labels):
        from dark_factory.domain import Issue

        assert self.user_read
        self.created.append((title, description, labels))
        return Issue(
            id="9",
            identifier="#9",
            title=title,
            state="open",
            dispatchable=True,
            url="https://example.test/9",
            labels=[*labels, "dark-factory"],
        )

    async def close(self):
        self.closed = True


def sources(tmp_path, *ids, kind="github"):
    from dark_factory.domain import Settings, Source

    workflow = tmp_path / "WORKFLOW.md"
    workflow.write_text(
        "---\ntracker:\n  kind: " + kind + "\n  provider:\n    repository: o/r\n"
        "    token_ref: keyring:github\n  active_states: [open]\n  terminal_states: [closed]\n---\nDo it.\n",
        encoding="utf-8",
    )
    store = Store(tmp_path)
    store.save_settings(
        Settings(sources=[Source(id=i, workflow=str(workflow), repository=str(tmp_path)) for i in ids])
    )
    store.close()


def writer(tmp_path):
    made = []

    def factory(config):
        made.append(FakeTracker(config))
        return made[-1]

    return Server(FactoryTools(tmp_path, allow_write=True, tracker_factory=factory)), made


def test_create_ticket_is_off_without_allow_write(tmp_path):
    journal(tmp_path)
    server = Server(FactoryTools(tmp_path))
    names = {
        t["name"]
        for t in server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    }
    assert "create_ticket" not in names
    refused = call(server, "create_ticket", {"title": "New"})
    assert refused["isError"] and "--allow-write" in refused["content"][0]["text"]


def test_create_ticket_opens_it_on_the_source_tracker(tmp_path):
    journal(tmp_path)
    sources(tmp_path, "api")
    before = (tmp_path / "factory.sqlite").read_bytes()
    server, made = writer(tmp_path)
    tools = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    create = next(t for t in tools if t["name"] == "create_ticket")
    assert create["annotations"]["readOnlyHint"] is False
    init = server.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}})["result"]
    assert "create_ticket" in init["instructions"]

    created = call(
        server, "create_ticket", {"title": "  Add export  ", "description": "CSV", "labels": ["ux", " "]}
    )
    assert not created["isError"], created
    value = created["structuredContent"]
    assert (value["identifier"], value["source"], value["url"]) == ("#9", "api", "https://example.test/9")
    assert made[0].created == [("Add export", "CSV", ["ux"])]
    assert made[0].closed
    assert made[0].config.kind == "github"
    assert (tmp_path / "factory.sqlite").read_bytes() == before  # The tracker, never the journal.


def test_create_ticket_chooses_among_several_sources(tmp_path):
    sources(tmp_path, "api", "web")
    server, made = writer(tmp_path)
    ambiguous = call(server, "create_ticket", {"title": "New"})
    assert ambiguous["isError"] and "api, web" in ambiguous["content"][0]["text"]
    assert call(server, "create_ticket", {"title": "New", "source": "nope"})["isError"]
    assert (
        call(server, "create_ticket", {"title": "New", "source": "web"})["structuredContent"]["source"]
        == "web"
    )
    assert len(made) == 1
    assert call(server, "create_ticket", {"title": "   ", "source": "web"})["isError"]


def test_create_ticket_reports_tracker_failures_without_details(tmp_path):
    sources(tmp_path, "api")

    class Failing(FakeTracker):
        async def create_issue(self, title, description, labels):
            raise RuntimeError("https://token@example.test leaked")

    class ReadOnly(FakeTracker):
        can_create = False

    for tracker, expected in ((Failing, "(RuntimeError)"), (ReadOnly, "cannot create")):
        server = Server(FactoryTools(tmp_path, allow_write=True, tracker_factory=tracker))
        failed = call(server, "create_ticket", {"title": "New"})
        assert failed["isError"] and expected in failed["content"][0]["text"]
        assert "token" not in failed["content"][0]["text"]


def test_create_ticket_refuses_demo_sources(tmp_path):
    sources(tmp_path, "demo", kind="demo")
    server, made = writer(tmp_path)
    assert call(server, "create_ticket", {"title": "New"})["isError"]
    assert made == []


def test_cli_allow_write_offers_create_ticket(tmp_path):
    journal(tmp_path)
    listing = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
    for flags, offered in (([], False), (["--allow-write"], True)):
        done = subprocess.run(
            [sys.executable, "-m", "dark_factory", "mcp", "--data-dir", str(tmp_path), *flags],
            input=listing.encode(),
            capture_output=True,
            timeout=60,
        )
        assert done.returncode == 0, done.stderr
        names = {t["name"] for t in json.loads(done.stdout)["result"]["tools"]}
        assert ("create_ticket" in names) is offered


def test_mcp_exposes_auto_trigger_metadata_and_create_ticket_note(tmp_path):
    from dark_factory.domain import Settings, Source

    journal(tmp_path)
    workflow = tmp_path / "WORKFLOW.md"
    workflow.write_text(
        "---\ntracker:\n  kind: github\n  provider:\n    repository: o/r\n"
        "    token_ref: keyring:github\n  active_states: [open]\n  terminal_states: [closed]\n---\nDo it.\n",
        encoding="utf-8",
    )
    store = Store(tmp_path)
    store.save_settings(
        Settings(
            sources=[
                Source(
                    id="api",
                    workflow=str(workflow),
                    repository=str(tmp_path),
                    auto_approve_labels=["agent-ready"],
                )
            ]
        )
    )
    run = store.get("runs", "r1")
    run.update(trigger="auto", trigger_label="agent-ready")
    store.put("runs", "r1", run)
    store.add_run_event("r1", {"event": "auto_approved", "label": "agent-ready"})
    store.close()

    server, _made = writer(tmp_path)
    ticket = call(server, "get_ticket", {"ticket": "#1"})["structuredContent"]
    assert ticket["runs"][0]["trigger"] == "auto"
    assert ticket["runs"][0]["trigger_label"] == "agent-ready"

    details = call(server, "get_run", {"run_id": "r1"})["structuredContent"]
    assert details["trigger"] == "auto"
    assert details["trigger_label"] == "agent-ready"
    assert any(a["event"] == "auto_approved" and a.get("label") == "agent-ready" for a in details["activity"])

    rejected = call(server, "create_ticket", {"title": "Auto task", "labels": ["agent-ready"]})
    assert rejected["isError"]
    assert "interdits" in rejected["content"][0]["text"]


def test_ticket_actions_are_bound_to_the_approved_run(tmp_path):
    import asyncio
    from pathlib import Path

    import httpx

    from dark_factory.config import Workflow
    from dark_factory.domain import AgentProfile, AutoLaunchRule, McpServer
    from dark_factory.orchestrator import approval_profile_hash, routing_hash
    from dark_factory.trackers import GitHubAdapter

    sources(tmp_path, "api")
    store = Store(tmp_path)
    settings = store.settings()
    source = settings.sources[0]
    for action, old_tool in (("refine", "refine_ticket"), ("plan", "publish_plan")):
        source.auto_launch_rules.append(AutoLaunchRule(tag="custom-" + action, profile=action))
        settings.profiles.append(
            AgentProfile(
                id=action,
                prompt=f"Appelle {old_tool}",
                mcp_servers=[
                    McpServer(name="factory", command="df", args=["mcp", "--ticket-action", action])
                ],
            )
        )
    store.save_settings(settings)
    workflow = Workflow(Path(source.source_config))
    writes = []
    record = dict(number=12, title="Fix", body="Old", state="open", assignees=[{"id": 7}])

    def handler(request):
        if request.method != "GET":
            writes.append((request.method, request.url.path, json.loads(request.content)))
            return httpx.Response(200, json={"html_url": "https://example.test/12"})
        if request.url.path == "/user":
            return httpx.Response(200, json={"id": 7})
        if request.url.path.endswith("/issues/12"):
            return httpx.Response(200, json=record)
        return httpx.Response(200, json={"id": 42, "full_name": "o/r"})

    def factory(config):
        return GitHubAdapter(
            config,
            type("Secrets", (), {"resolve": lambda self, ref: "test"})(),
            transport=httpx.MockTransport(handler),
        )

    for action, name in (("refine", "update_description"), ("plan", "add_comment")):
        profile = next(p for p in store.settings().profiles if p.id == action)
        assert profile.ticket_actions == {name}
        assert name in profile.prompt
        if action == "plan":
            assert profile.prompt.count("## Plan d’implémentation proposé") == 1
        tag = "custom-" + action
        record["labels"] = [{"name": tag}]
        adapter = factory(workflow.config.tracker)
        adapter._scope, adapter._user = {"id": 42, "full_name": "o/r"}, {"id": 7}
        ticket = adapter.to_issue(record)
        asyncio.run(adapter.close())
        store.put("issues", ticket.id, dict(id=ticket.id, source_id="api", run_id=action))
        store.put(
            "runs",
            action,
            dict(
                id=action,
                source_id="api",
                issue_id=ticket.id,
                profile_id=action,
                profile_hash=approval_profile_hash(profile),
                routing_hash=routing_hash(source),
                status="running",
                trigger="auto",
                trigger_labels=[tag],
                workflow_hash=workflow.hash,
                issue_fingerprint=ticket.fingerprint(),
            ),
        )
        tools = FactoryTools(
            tmp_path, actions=["add_comment", "update_description"], run_id=action, tracker_factory=factory
        )
        server = Server(tools)
        assert set(server.tools_offered) == {name}
        other = "add_comment" if action == "refine" else "update_description"
        assert server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": other}})[
            "error"
        ]
        assert server.call(name, {"content": "   "})["isError"]
        if action == "refine":
            assert server.call(name, {"content": "Old"})["isError"]
        approved = store.get("runs", action)
        for override in ({"trigger": "manual"}, {"profile_hash": "changed"}, {"status": "completed"}):
            store.put("runs", action, approved | override)
            assert server.call(name, {"content": "New"})["isError"]
        store.put("runs", action, approved)
        assert server.call(name, {"content": "New", "ticket": "other"})["isError"]
        record["body"] = "Changed"
        assert server.call(name, {"content": "New"})["isError"]
        record["body"] = "Old"
        assert not server.call(name, {"content": "New"})["isError"]
        assert server.call(name, {"content": "New"})["isError"]
        tools.close()
    store.close()
    assert writes == [
        ("PATCH", "/repos/o/r/issues/12", {"body": "New"}),
        ("POST", "/repos/o/r/issues/12/comments", {"body": "New"}),
    ]


def test_linux_write_server_restores_only_missing_session_bus(monkeypatch, tmp_path):
    import io
    import os
    from pathlib import Path
    from types import SimpleNamespace

    import pytest

    from dark_factory.mcp_server import main

    if sys.platform != "linux":
        pytest.skip("Linux session bus")
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    uid = os.getuid()
    socket_path = Path(f"/run/user/{uid}/bus")
    monkeypatch.setattr(Path, "is_socket", lambda path: path == socket_path)
    original_stat = Path.stat
    owner = uid + 1
    monkeypatch.setattr(
        Path,
        "stat",
        lambda path, **kw: (
            SimpleNamespace(st_uid=owner) if path == socket_path else original_stat(path, **kw)
        ),
    )

    def start(**kwargs):
        main(tmp_path, io.BytesIO(), io.BytesIO(), **kwargs)
        return os.environ.get("DBUS_SESSION_BUS_ADDRESS")

    assert start(allow_write=True) is None
    owner = uid
    assert start() is None
    assert start(actions=["add_comment"], run_id="missing") == f"unix:path={socket_path}"
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/custom")
    assert start(allow_write=True) == "unix:path=/custom"
