"""MCP servers declared in a profile reach the agent's ACP session (lot 4, first part)."""

import asyncio
import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from dark_factory.agents import ACPSession
from dark_factory.config import AgentConfig
from dark_factory.domain import AgentProfile, McpServer, Settings
from dark_factory.orchestrator import Orchestrator, profile_hash
from dark_factory.store import Store

AGENT = """
import asyncio, json, sys
from acp import Agent, InitializeResponse, NewSessionResponse, run_agent

class Recorder(Agent):
    async def initialize(self, protocol_version, **kwargs):
        return InitializeResponse(protocol_version=1)

    async def new_session(self, cwd, mcp_servers=None, **kwargs):
        with open(sys.argv[1], "w") as out:
            json.dump([s.model_dump(mode="json", exclude_none=True) for s in mcp_servers or []], out)
        return NewSessionResponse(session_id="recorded")

    async def cancel(self, session_id, **kwargs):
        pass

asyncio.run(run_agent(Recorder()))
"""


class Backend:
    isolated = False

    def __init__(self, script, output, missing=()):
        self.script, self.output, self.missing = script, output, set(missing)

    def agent_command(self, name, profile):
        return [sys.executable, str(self.script), str(self.output)]

    def workspace_path(self, name):
        return str(Path.cwd())

    def mcp_command(self, name, command):
        return None if command in self.missing else "/opt/bin/" + command


async def start_session(tmp_path, profile, servers, missing=()):
    script, output = tmp_path / "agent.py", tmp_path / "servers.json"
    script.write_text(AGENT, encoding="utf-8")
    events = []

    async def emit(event):
        events.append(event)

    session = ACPSession(Backend(script, output, missing), "df-t", profile, AgentConfig(), emit, servers)
    try:
        await session.start()
    finally:
        await session.close()
    return json.loads(output.read_text()), events


async def test_profile_servers_are_given_to_new_session_with_resolved_secrets(tmp_path):
    server = McpServer(
        name="docs",
        command="docs-mcp",
        args=["--stdio"],
        env={"MODE": "read"},
        secret_env={"DOCS_TOKEN": "keyring:docs"},
    )
    received, events = await start_session(
        tmp_path, AgentProfile(mcp_servers=[server]), [(server, {"MODE": "read", "DOCS_TOKEN": "t0ken"})]
    )
    assert received == [
        {
            "name": "docs",
            "command": "/opt/bin/docs-mcp",
            "args": ["--stdio"],
            "env": [{"name": "MODE", "value": "read"}, {"name": "DOCS_TOKEN", "value": "t0ken"}],
        }
    ]
    assert events[0]["mcp_servers"] == ["docs"]
    assert "t0ken" not in json.dumps(events)


async def test_missing_command_and_agents_ignoring_mcp_are_reported(tmp_path):
    kept, gone = McpServer(name="kept", command="kept-mcp"), McpServer(name="gone", command="gone-mcp")
    profile = AgentProfile(id="pi", command=["pi-acp"], mcp_servers=[kept, gone])
    received, events = await start_session(tmp_path, profile, [(kept, {}), (gone, {})], missing={"gone-mcp"})
    assert [s["name"] for s in received] == ["kept"]
    skipped = next(e for e in events if e["event"] == "mcp_servers_skipped")["servers"]
    assert skipped == [
        {"name": "gone", "reason": "command_not_found"},
        {"name": "kept", "reason": "agent_ignores_mcp"},
    ]


async def test_no_server_means_an_empty_list_and_no_warning(tmp_path):
    received, events = await start_session(tmp_path, AgentProfile(), [])
    assert received == []
    assert [e["event"] for e in events] == ["session_started"]
    assert "mcp_servers" not in events[0]


def test_server_declarations_are_validated():
    with pytest.raises(ValidationError):
        McpServer(name="bad name", command="x")
    with pytest.raises(ValidationError):
        McpServer(name="x", command="x", secret_env={"TOKEN": "ghp_literal_token"})
    with pytest.raises(ValidationError):
        McpServer(name="x", command="x", env={"1BAD": "v"})
    with pytest.raises(ValidationError):
        AgentProfile(mcp_servers=[McpServer(name="a", command="x"), McpServer(name="a", command="y")])
    assert McpServer(name="x", command="x", secret_env={"A": "$A_TOKEN", "B": "keyring:b"})
    assert AgentProfile(command=["C:\\tools\\pi-acp.exe"]).forwards_mcp is False
    assert AgentProfile(command=["claude-agent-acp"]).forwards_mcp is True


def test_profile_hash_preserves_earlier_approvals_and_includes_optional_settings():
    from dark_factory.domain import digest

    profile = AgentProfile()
    legacy = digest(profile.model_dump(exclude={"mcp_servers", "prompt", "skills", "inherit_prompt"}))
    assert profile_hash(profile) == legacy
    assert profile_hash(AgentProfile(prompt="  ")) == legacy
    assert profile_hash(AgentProfile(prompt="Custom instructions")) != legacy
    with_mcp = AgentProfile(mcp_servers=[McpServer(name="a", command="x")])
    before_prompt = digest(with_mcp.model_dump(exclude={"prompt", "skills", "inherit_prompt"}))
    assert profile_hash(with_mcp) == before_prompt != legacy


async def test_worker_resolves_server_secrets_and_redacts_them(tmp_path, monkeypatch):
    from dark_factory.demo import configure_demo

    monkeypatch.setenv("DOCS_TOKEN_FOR_TEST", "very-secret-value")
    store = Store(tmp_path)
    backend = await configure_demo(store)
    server = McpServer(name="docs", command="docs-mcp", secret_env={"TOKEN": "$DOCS_TOKEN_FOR_TEST"})
    settings = store.settings()
    store.save_settings(
        Settings.model_validate(
            {**settings.model_dump(), "profiles": [AgentProfile(mcp_servers=[server]).model_dump()]}
        )
    )
    received = {}

    class Session:
        def __init__(self, backend, name, profile, config, emit, mcp_servers=()):
            received["servers"], self.emit = mcp_servers, emit

        async def start(self):
            await self.emit({"event": "session_started", "session_id": "s"})

        async def turn(self, prompt):
            return "token was very-secret-value"

        async def close(self):
            pass

    engine = Orchestrator(store, demo=True, backend=backend, session_factory=Session)
    try:
        await engine.configure_sources()
        await engine.tick(force=True)
        run = await engine.decide("demo:1", "approve")
        await engine.tick()
        # Allow for native Git process startup on Windows without weakening the assertions below.
        await asyncio.wait_for(
            asyncio.gather(*list(engine.running.values()), return_exceptions=True),
            30 if sys.platform == "win32" else 10,
        )
        assert [(s.name, env) for s, env in received["servers"]] == [("docs", {"TOKEN": "very-secret-value"})]
        assert "very-secret-value" not in json.dumps(store.run_with_events(run["id"]))
    finally:
        await engine.close()
        store.close()


def test_ticket_server_only_receives_automatic_run_id(tmp_path):
    store = Store(tmp_path)
    try:
        engine = Orchestrator(store)
        args = ["mcp", "--ticket-action", "add_comment"]
        profile = AgentProfile(mcp_servers=[McpServer(name="factory", command="df", args=args)])
        assert engine.mcp_servers(profile) == ([], [])
        assert engine.mcp_servers(profile, {"trigger": "manual"}) == ([], [])
        servers, _ = engine.mcp_servers(profile, {"trigger": "auto", "id": "current"})
        assert servers[0][0].args == [*args, "--run-id", "current"]
        assert profile.mcp_servers[0].args == args
    finally:
        store.close()
