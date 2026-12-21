import asyncio
import json
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from acp.schema import (
    AgentCapabilities,
    Implementation,
    InitializeResponse,
    SessionCapabilities,
    SessionListCapabilities,
)
from test_worktrees import desktop as desktop

from dark_factory import sessions, terminals, worktrees
from dark_factory.domain import AgentProfile, FactoryError, Source
from dark_factory.orchestrator import approval_profile_hash


def claude_profile():
    return AgentProfile(
        id="claude",
        command=["claude-agent-acp", "--private-option=do-not-copy"],
        secret_env={"TOKEN": "$PRIVATE_TOKEN"},
    )


def test_commands_quote_exact_ids_paths_and_never_copy_profile_secrets():
    profile = claude_profile()
    command = sessions.claude_command(
        profile,
        "exact-id",
        "C:\\work's [folder]",
        platform="win32",
        which=lambda _: "C:\\Program Files\\Claude\\agent.cmd",
    )
    assert command == (
        "Set-Location -LiteralPath 'C:\\work''s [folder]'\n"
        "& 'C:\\Program Files\\Claude\\agent.cmd' '--cli' '--resume' 'exact-id'"
    )
    assert "PRIVATE_TOKEN" not in command and "private-option" not in command
    with pytest.raises(FactoryError, match="Identifiant incompatible"):
        sessions.claude_command(profile, "id'$(example); exact", "path")
    fallback = sessions.claude_command(
        profile,
        "exact-id",
        "/tmp/work's folder",
        platform="linux",
        which=lambda name: "/bin/claude" if name == "claude" else None,
    )
    assert shlex.split(fallback.splitlines()[1]) == ["/bin/claude", "--resume", "exact-id"]
    assert shlex.split(fallback.splitlines()[0]) == ["cd", "--", "/tmp/work's folder"]
    direct = sessions.claude_command(
        AgentProfile(command=["C:/Tools/claude.exe"]),
        "exact-id",
        "C:/work",
        platform="win32",
        which=lambda name: name if name.startswith("C:/Tools/") else None,
    )
    assert "'C:/Tools/claude.exe' '--resume' 'exact-id'" in direct and "--cli" not in direct
    with pytest.raises(FactoryError, match="compatible"):
        sessions.claude_command(AgentProfile(), "id", "path")
    with pytest.raises(FactoryError, match="absent"):
        sessions.claude_command(profile, "id", "path", which=lambda _: None)


def test_node_adapter_resume_keeps_the_script_but_omits_private_arguments(tmp_path):
    script = tmp_path / "node_modules/@agentclientprotocol/claude-agent-acp/dist/index.js"
    script.parent.mkdir(parents=True)
    script.touch()
    node = "C:/Program Files/nodejs/node.EXE"
    profile = AgentProfile(command=[node, str(script), "--private-option=do-not-copy"])
    command = sessions.claude_command(
        profile, "historical-id", "C:/work's [folder]", platform="win32", which=lambda name: node
    )
    assert "& 'C:/Program Files/nodejs/node.EXE'" in command
    assert str(script).replace("'", "''") in command
    assert "'--cli' '--resume' 'historical-id'" in command
    assert "private-option" not in command
    fallback = sessions.claude_command(
        profile,
        "historical-id",
        "/work",
        platform="linux",
        which=lambda name: "/bin/claude" if name == "claude" else None,
    )
    assert shlex.split(fallback.splitlines()[1]) == ["/bin/claude", "--resume", "historical-id"]
    script.unlink()
    with pytest.raises(FactoryError, match="absent"):
        sessions.claude_command(
            profile, "historical-id", "/work", which=lambda name: node if name == node else None
        )
    with pytest.raises(FactoryError, match="compatible"):
        sessions.claude_command(AgentProfile(command=["node", "unrelated.js"]), "id", "/work")


def test_vscode_task_runs_only_once_and_preserves_arguments(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions.tempfile, "tempdir", str(tmp_path))
    worktree = tmp_path / "worktree with spaces"
    worktree.mkdir()
    output = tmp_path / "calls.txt"
    script = tmp_path / "check launch.py"
    script.write_text(
        "import pathlib, sys\n"
        "assert pathlib.Path.cwd() == pathlib.Path(sys.argv[2])\n"
        "with pathlib.Path(sys.argv[1]).open('a') as output:\n"
        "    output.write(sys.argv[3] + '\\n')\n"
    )
    workspace = sessions.vscode_workspace(
        str(worktree), [sys.executable, str(script), str(output), str(worktree), "exact-id"]
    )
    assert not workspace.is_relative_to(worktree)
    data = json.loads(workspace.read_text(encoding="utf-8"))
    task = data["tasks"]["tasks"][0]
    assert data["folders"] == [{"path": str(worktree)}]
    assert task["type"] == "process" and task["runOptions"] == {"runOn": "folderOpen"}
    assert task["presentation"]["focus"] is True and task["args"][-1] == "exact-id"
    for _ in range(2):
        subprocess.run([task["command"], *task["args"]], cwd=worktree, check=True)
    assert output.read_text() == "exact-id\n"
    assert list(worktree.iterdir()) == []


@pytest.mark.parametrize("native_available", [True, False])
async def test_vscode_resumes_selected_session_without_new_run(
    desktop, monkeypatch, tmp_path, native_available
):
    client, store, run, launch, _, _ = configure_session(desktop)
    historical = run | {"id": "earlier", "session_id": "historical-id"}
    store.put("runs", "earlier", historical)
    before = store.all("runs")
    monkeypatch.setattr(sessions.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(sessions, "find_session", AsyncMock(return_value={}))
    executables = {"claude-agent-acp": "/bin/adapter"}
    if native_available:
        executables["claude"] = "/bin/claude"
    monkeypatch.setattr(sessions.shutil, "which", lambda name, **_: executables.get(name))
    result = client.post("/api/v1/runs/earlier/resume-session", json={"target": "vscode"})
    assert result.status_code == 200 and result.json()["session_id"] == "historical-id"
    workspace = Path(launch.await_args.args[1])
    launch.assert_awaited_once_with("Code", str(workspace), new_window=True)
    task = json.loads(workspace.read_text(encoding="utf-8"))["tasks"]["tasks"][0]
    entrypoint = ["/bin/claude"] if native_available else ["/bin/adapter", "--cli"]
    assert task["args"][-len(entrypoint) - 2 :] == [*entrypoint, "--resume", "historical-id"]
    assert store.all("runs") == before and not store.run_events("earlier")


def configure_session(desktop):
    client, store, run, launch = desktop
    profile = claude_profile().model_copy(update={"secret_env": {}})
    engine = client.app.state.orchestrator
    engine.settings.profiles = [profile]
    run.update(
        issue_id="ticket",
        source_id="source",
        status="failed",
        session_id="exact-original-session",
        profile_id=profile.id,
        agent_command=profile.command,
        approved_at="2026-01-01",
        resume_capabilities={"load": True, "list": True},
        final_message="Original result",
    )
    store.put("runs", run["id"], run)
    store.put("issues", "ticket", {"id": "ticket"})
    return client, store, run, launch, engine, profile


async def test_resume_api_preserves_run_and_uses_selected_historical_session(desktop, monkeypatch):
    client, store, run, launch, engine, profile = configure_session(desktop)
    earlier = run | {"id": "earlier", "session_id": "historical-id", "approved_at": "2025-01-01"}
    store.put("runs", "earlier", earlier)
    lookup = AsyncMock(return_value={"title": "Exact conversation", "date": "2026-01-01"})
    monkeypatch.setattr(sessions, "find_session", lookup)
    monkeypatch.setattr(worktrees, "launchers", lambda: {"zed": "Zed"})
    monkeypatch.setattr(sessions.shutil, "which", lambda *a, **k: "claude-agent-acp")
    values = client.get("/api/v1/issues/ticket/sessions").json()
    assert [v["session_id"] for v in values] == ["exact-original-session", "historical-id"]
    assert values[0]["targets"] == ["acp_id", "zed", "zed_terminal", "vscode", "claude_code"]
    response = client.post("/api/v1/runs/earlier/resume-session", json={"target": "claude_code"})
    assert response.status_code == 200 and "historical-id" in response.json()["command"]
    assert lookup.call_args.args[1]["id"] == "earlier"
    response = client.post("/api/v1/runs/test/resume-session", json={"target": "zed"})
    assert response.status_code == 200
    assert "Thread History → Import Threads" in response.json()["instructions"]
    launch.assert_awaited_with("Zed", run["workspace"]["path"])
    assert len(store.all("runs")) == 2 and store.get("runs", "test")["final_message"] == "Original result"
    assert not store.run_events("test")


@pytest.mark.parametrize("target", ["claude_code", "zed_terminal", "vscode"])
async def test_resume_rejects_active_missing_changed_and_foreign_workspaces(desktop, monkeypatch, target):
    client, store, run, _, engine, profile = configure_session(desktop)
    endpoint = "/api/v1/runs/test/resume-session"
    for update, code in [
        ({"status": "running"}, "session_active"),
        ({"workspace_removed": True}, "workspace_unavailable"),
        ({"session_id": None}, "session_unavailable"),
        ({"agent_command": ["another-agent"]}, "session_profile_changed"),
        ({"workspace": run["workspace"] | {"path": "C:/foreign"}}, "invalid_workspace"),
    ]:
        store.put("runs", "test", run | update)
        result = client.post(endpoint, json={"target": target})
        assert result.json()["error"]["code"] == code
    store.put("runs", "test", run)
    monkeypatch.setattr(
        sessions, "find_session", AsyncMock(side_effect=FactoryError("session_not_found", "Missing"))
    )
    monkeypatch.setattr(worktrees, "launchers", lambda: {"zed": "Zed"})
    assert client.post(endpoint, json={"target": "zed"}).json()["error"]["code"] == "session_not_found"
    assert client.post(endpoint, json={"target": "acp_id"}).json() == {"session_id": "exact-original-session"}
    assert client.post(endpoint, json={"target": "shell"}).status_code == 422
    assert client.post(endpoint, json={"target": "zed", "path": "elsewhere"}).status_code == 422


@pytest.fixture
def zed_terminal(desktop, monkeypatch):
    client, store, run, launch, engine, profile = configure_session(desktop)
    lookup = AsyncMock(return_value={"title": "Conversation"})
    argv = Mock(return_value=["terminal", "encoded-command"])
    terminal = AsyncMock()
    monkeypatch.setattr(sessions, "find_session", lookup)
    monkeypatch.setattr(sessions.shutil, "which", lambda *a, **k: "claude-agent-acp")
    monkeypatch.setattr(worktrees, "launchers", lambda: {"zed": "Zed"})
    monkeypatch.setattr(terminals, "terminal_argv", argv)
    monkeypatch.setattr(terminals, "launch", terminal)
    return client, store, run, launch, engine, profile, lookup, argv, terminal


async def test_zed_and_terminal_resume_the_selected_history_under_the_workspace_lock(zed_terminal):
    client, store, run, editor, engine, _, lookup, argv, terminal = zed_terminal
    historical = run | {"id": "earlier", "session_id": "historical-id"}
    store.put("runs", "earlier", historical)
    before = store.all("runs")
    launched = []

    async def open_editor(*args):
        assert engine.lock.locked()
        launched.append(("editor", args))

    async def open_terminal(*args):
        assert engine.lock.locked()
        launched.append(("terminal", args))

    editor.side_effect, terminal.side_effect = open_editor, open_terminal
    result = client.post("/api/v1/runs/earlier/resume-session", json={"target": "zed_terminal"})
    assert result.status_code == 200 and result.json()["session_id"] == "historical-id"
    assert "Zed et terminal de reprise ouverts" in result.json()["instructions"]
    assert "Import Threads" not in result.json()["instructions"]
    command = argv.call_args.args[0]
    assert "historical-id" in command and "--resume" in command
    assert "exact-original-session" not in command and "private-option" not in command
    directory = run["workspace"]["path"]
    assert launched == [
        ("editor", ("Zed", directory)),
        ("terminal", (["terminal", "encoded-command"], directory)),
    ]
    assert lookup.call_args.args[1]["id"] == "earlier"
    assert store.all("runs") == before and not store.run_events("earlier")


@pytest.mark.parametrize(
    "failure,code",
    [
        ("cli", "claude_cli_unavailable"),
        ("terminal", "terminal_unavailable"),
        ("zed", "launcher_unavailable"),
        ("history", "session_not_found"),
        ("profile", "session_not_claude"),
        ("editor_launch", "open_failed"),
        ("terminal_launch", "terminal_open_failed"),
    ],
)
async def test_zed_terminal_failure_does_not_launch_an_unverified_session(
    zed_terminal, monkeypatch, failure, code
):
    client, store, run, editor, engine, _, lookup, argv, terminal = zed_terminal
    if failure == "cli":
        monkeypatch.setattr(sessions.shutil, "which", lambda *a, **k: None)
    elif failure == "terminal":
        argv.side_effect = FactoryError(code, "Terminal absent")
    elif failure == "zed":
        monkeypatch.setattr(worktrees, "launchers", lambda: {})
    elif failure == "history":
        lookup.side_effect = FactoryError(code, "Historique absent")
    elif failure == "profile":
        profile = AgentProfile(id="other", command=["other-agent"])
        engine.settings.profiles = [profile]
        run = run | {"profile_id": profile.id, "agent_command": profile.command}
        store.put("runs", run["id"], run)
        assert "zed_terminal" not in client.get("/api/v1/issues/ticket/sessions").json()[0]["targets"]
    elif failure == "editor_launch":
        editor.side_effect = OSError("private details")
    else:
        terminal.side_effect = OSError("private details")
    before = store.all("runs")
    result = client.post("/api/v1/runs/test/resume-session", json={"target": "zed_terminal"})
    assert result.json()["error"]["code"] == code and "private details" not in result.text
    if failure not in {"editor_launch", "terminal_launch"}:
        editor.assert_not_awaited()
    if failure != "terminal_launch":
        terminal.assert_not_awaited()
    if failure == "terminal_launch":
        assert "Zed est ouvert" in result.json()["error"]["message"]
    assert store.all("runs") == before and not store.run_events("test")


async def test_native_claude_resume_is_available_without_acp_history_support(zed_terminal):
    client, store, run, editor, _, _, lookup, _, terminal = zed_terminal
    store.put("runs", run["id"], run | {"resume_capabilities": {"list": False, "load": False}})
    summary = client.get("/api/v1/issues/ticket/sessions").json()[0]
    assert summary["targets"] == ["acp_id", "zed_terminal", "vscode", "claude_code"]
    result = client.post("/api/v1/runs/test/resume-session", json={"target": "zed_terminal"})
    assert result.status_code == 200
    lookup.assert_not_awaited()
    editor.assert_awaited_once()
    terminal.assert_awaited_once()


@pytest.mark.parametrize("changed_hash", [False, True])
async def test_historical_node_sessions_are_offered_without_migrating_or_relaunching_runs(
    zed_terminal, tmp_path, monkeypatch, changed_hash
):
    client, store, run, _, engine, _, lookup, argv, terminal = zed_terminal
    script = tmp_path / "node_modules/@agentclientprotocol/claude-agent-acp/dist/index.js"
    script.parent.mkdir(parents=True)
    script.touch()
    profile = AgentProfile(id="claude", command=["node.exe", str(script)])
    monkeypatch.setattr(
        sessions.shutil, "which", lambda name, *a, **k: "C:/node.exe" if name == "node.exe" else None
    )
    engine.settings.profiles = [profile]
    engine.settings.sources = [
        Source(id="source", profile=profile.id, workflow="unused", repository="unused")
    ]
    historical = {
        key: value
        for key, value in run.items()
        if key
        not in {
            "profile_id",
            "agent_command",
            "resume_capabilities",
        }
    }
    historical["profile_hash"] = "old-profile-hash" if changed_hash else approval_profile_hash(profile)
    store.put("runs", run["id"], historical)
    result = client.get("/api/v1/issues/ticket/sessions")
    assert result.status_code == 200 and result.json()[0]["unavailable"] is None
    assert "zed_terminal" in result.json()[0]["targets"]
    result = client.post("/api/v1/runs/test/resume-session", json={"target": "zed_terminal"})
    assert result.status_code == 200
    # Each shell quotes in its own way: PowerShell always, POSIX only when a value needs it.
    if sys.platform == "win32":

        def quote(value):
            return "'" + value.replace("'", "''") + "'"
    else:
        quote = shlex.quote
    expected = ["C:/node.exe", str(script), "--cli", "--resume", "exact-original-session"]
    assert " ".join(quote(arg) for arg in expected) in argv.call_args.args[0]
    if changed_hash:
        lookup.assert_awaited_once()
    else:
        lookup.assert_not_awaited()
    terminal.assert_awaited_once()
    assert store.get("runs", run["id"]) == historical and not store.run_events(run["id"])


def test_legacy_profile_requires_matching_recorded_approval():
    profile = claude_profile()
    engine = SimpleNamespace(settings=SimpleNamespace(profiles=[profile]))
    run = {"profile_hash": approval_profile_hash(profile)}
    assert sessions.compatible_profile(engine, run) == profile
    with pytest.raises(FactoryError, match="ancienne session"):
        sessions.compatible_profile(engine, run | {"profile_hash": "different"})


async def test_session_list_checks_capabilities_paginates_and_never_creates_a_session(desktop, monkeypatch):
    _, _, run, _, engine, profile = configure_session(desktop)
    workspace = await worktrees.validate_worktree(engine, run)
    backend = engine.backend_for(run)
    proc = SimpleNamespace(stderr=SimpleNamespace(read=AsyncMock(return_value=b"")))
    proc.stdin, proc.stdout = object(), object()
    monkeypatch.setattr(backend, "spawn_agent", AsyncMock(return_value=proc))
    conn = SimpleNamespace(
        initialize=AsyncMock(
            return_value=InitializeResponse(
                protocol_version=1,
                agent_info=Implementation(name="claude", version="1"),
                agent_capabilities=AgentCapabilities(
                    load_session=True,
                    session_capabilities=SessionCapabilities(list=SessionListCapabilities()),
                ),
            )
        ),
        list_sessions=AsyncMock(
            side_effect=[
                SimpleNamespace(sessions=[], next_cursor="next"),
                SimpleNamespace(
                    sessions=[
                        SimpleNamespace(
                            session_id=run["session_id"],
                            cwd=workspace.path,
                            title="My conversation",
                            updated_at="2026-01-01",
                        )
                    ],
                    next_cursor=None,
                ),
            ]
        ),
        close=AsyncMock(),
        new_session=AsyncMock(),
        load_session=AsyncMock(),
    )
    monkeypatch.setattr(sessions, "connect_to_agent", lambda *a, **k: conn)
    result = await asyncio.wait_for(sessions.find_session(engine, run, profile, workspace), 5)
    assert result["session_id"] == "exact-original-session" and result["title"] == "My conversation"
    assert conn.list_sessions.call_args.kwargs["cursor"] == "next"
    conn.new_session.assert_not_awaited()
    conn.load_session.assert_not_awaited()
    assert not backend.names
    conn.initialize.return_value = InitializeResponse(protocol_version=1)
    with pytest.raises(FactoryError, match="import"):
        await sessions.find_session(engine, run, profile, workspace)
    assert not backend.names
