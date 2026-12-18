import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from dark_factory import agent_auth
from dark_factory.api import create_app
from dark_factory.domain import AgentProfile, FactoryError, Settings, Source


@pytest.mark.parametrize(
    "logged_in,exit_code,status",
    [
        (True, 0, "authenticated"),
        (False, 1, "required"),
        (False, 0, "required"),
        (True, 1, "unknown"),
        (False, 2, "unknown"),
        (None, 0, "unknown"),
    ],
)
async def test_auth_status_uses_runtime_environment_and_never_returns_cli_credentials(
    monkeypatch,
    logged_in,
    exit_code,
    status,
):
    monkeypatch.setenv("TRACKER_TEST_SECRET", "board-token")
    output = json.dumps({"loggedIn": logged_in, "email": "private@example.org", "token": "private-token"})
    proc = SimpleNamespace(returncode=exit_code, communicate=AsyncMock(return_value=(output.encode(), None)))
    spawn = AsyncMock(return_value=proc)
    monkeypatch.setattr(agent_auth.asyncio, "create_subprocess_exec", spawn)
    profile = AgentProfile(
        id="claude", command=["claude-agent-acp"], secret_env={"ANTHROPIC_API_KEY": "$KEY"}
    )
    vault = SimpleNamespace(resolve=lambda ref: "profile-key")
    result = await agent_auth.authentication(profile, secrets=vault)
    assert result["status"] == status
    assert "private" not in json.dumps(result) and "profile-key" not in json.dumps(result)
    args, kwargs = spawn.call_args
    assert args == ("claude-agent-acp", "--cli", "auth", "status", "--json")
    assert kwargs["env"]["ANTHROPIC_API_KEY"] == "profile-key"
    assert "TRACKER_TEST_SECRET" not in kwargs["env"]
    if status in {"authenticated", "required"}:
        assert "auth" in result["login_command"] and "login" in result["login_command"]
    else:
        assert result["login_command"] is None


@pytest.mark.parametrize(
    "command",
    [
        ["dcode", "--acp"],
        ["custom-agent"],
        ["node", "unrelated.js"],
        ["claude-agent-acp", "--custom-option"],
    ],
)
async def test_unsupported_profiles_are_unverified_without_guessing_a_command(monkeypatch, command):
    spawn = AsyncMock()
    monkeypatch.setattr(agent_auth.asyncio, "create_subprocess_exec", spawn)
    result = await agent_auth.authentication(AgentProfile(command=command))
    assert result["status"] == "unknown" and result["login_command"] is None
    spawn.assert_not_called()


@pytest.mark.parametrize("mode", ["demo", "podman"])
async def test_nonlocal_mode_never_uses_host_login(monkeypatch, mode):
    spawn = AsyncMock()
    monkeypatch.setattr(agent_auth.asyncio, "create_subprocess_exec", spawn)
    result = await agent_auth.authentication(AgentProfile(command=["claude-agent-acp"]), mode=mode)
    assert result["status"] == "unknown" and result["login_command"] is None
    spawn.assert_not_called()


def test_windows_node_adapter_paths_and_powershell_quoting(monkeypatch):
    command = [
        r"C:\Program Files\nodejs\node.exe",
        r"C:\Users\O'Brien\npm\node_modules\@agentclientprotocol\claude-agent-acp\dist\index.js",
    ]
    assert agent_auth.claude_command(command) == command
    monkeypatch.setattr(agent_auth.os, "name", "nt")
    text = agent_auth.terminal_command([*command, "--cli", "auth", "login"])
    assert text.startswith("& 'C:\\Program Files\\nodejs\\node.exe'")
    assert "O''Brien" in text


@pytest.mark.parametrize("failure", ["timeout", "invalid_json", "unavailable"])
async def test_probe_failure_is_unknown_and_timeout_reaps_process(monkeypatch, failure):
    proc = SimpleNamespace(
        returncode=None if failure == "timeout" else 0,
        communicate=AsyncMock(
            side_effect=TimeoutError() if failure == "timeout" else None,
            return_value=(b"not json with private-token", None),
        ),
        kill=Mock(),
        wait=AsyncMock(),
    )
    spawn = AsyncMock(
        side_effect=OSError("private-token") if failure == "unavailable" else None, return_value=proc
    )
    monkeypatch.setattr(agent_auth.asyncio, "create_subprocess_exec", spawn)
    result = await agent_auth.authentication(AgentProfile(command=["claude-agent-acp"]))
    assert result["status"] == "unknown" and "private-token" not in json.dumps(result)
    if failure == "timeout":
        proc.kill.assert_called_once()
        proc.wait.assert_awaited_once()


async def test_missing_profile_secret_is_distinct_from_logged_out(monkeypatch):
    spawn = AsyncMock()
    monkeypatch.setattr(agent_auth.asyncio, "create_subprocess_exec", spawn)
    vault = SimpleNamespace(resolve=Mock(side_effect=FactoryError("missing_secret", "private")))
    profile = AgentProfile(command=["claude-agent-acp"], secret_env={"ANTHROPIC_API_KEY": "$KEY"})
    result = await agent_auth.authentication(profile, secrets=vault)
    assert result["status"] == "missing_secret" and result["login_command"] is None
    spawn.assert_not_called()


@pytest.mark.parametrize(
    "status,used,ready,verified",
    [
        ("required", True, False, False),
        ("required", False, True, True),
        ("unknown", True, True, False),
        ("authenticated", True, True, True),
    ],
)
async def test_doctor_distinguishes_installation_connection_and_unused_profiles(
    monkeypatch,
    status,
    used,
    ready,
    verified,
):
    profiles = [AgentProfile(id="claude"), AgentProfile(id="other")]

    async def probe(profile, **kwargs):
        return {
            "profile_id": profile.id,
            "status": status if profile.id == "claude" else "authenticated",
            "message": "connection check",
        }

    monkeypatch.setattr(agent_auth, "authentication", probe)
    settings = Settings(
        profiles=profiles,
        sources=[
            Source(
                id="s",
                workflow="workflow.md",
                repository="repo",
                profile="claude" if used else "other",
            )
        ],
    )
    result = await agent_auth.authentication_checks(
        {"execution_mode": "local", "ready": True, "checks": [{"name": "git", "ready": True}]},
        settings,
    )
    assert result["ready"] is ready
    assert result["authentication_verified"] is verified
    assert result["checks"][0] == {"name": "git", "ready": True}


def test_connection_endpoints_use_saved_source_profile_and_require_local_session(tmp_path, monkeypatch):
    probe = AsyncMock(return_value={"status": "required", "profile_id": "demo"})
    monkeypatch.setattr("dark_factory.orchestrator.authentication", probe)
    with TestClient(create_app(tmp_path, demo=True, token="session-token")) as client:
        assert client.get("/api/v1/sources/demo/authentication").status_code == 401
        client.headers["Authorization"] = "Bearer session-token"
        assert client.get("/api/v1/sources/demo/authentication").json()["status"] == "required"
        assert client.get("/api/v1/profiles/dcode/authentication").json()["status"] == "required"
        assert probe.call_count == 2
        assert probe.call_args.kwargs["mode"] == "demo"
        assert client.get("/api/v1/profiles/absent/authentication").status_code == 404
        assert client.get("/api/v1/sources/absent/authentication").status_code == 404
