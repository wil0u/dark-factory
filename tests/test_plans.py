from pathlib import Path
from types import SimpleNamespace

import pytest
from acp import RequestError
from acp.schema import PermissionOption, ToolCallUpdate
from fastapi.testclient import TestClient

from dark_factory.agents import ACPClient
from dark_factory.api import create_app
from dark_factory.domain import Settings, Source
from dark_factory.execution import process, source_sha
from dark_factory.local import LocalBackend

TOKEN = "local-test-session"


async def test_read_only_client_refuses_writes_and_keeps_the_proposed_plan():
    events = []

    async def emit(value):
        events.append(value)

    backend = SimpleNamespace(isolated=True)
    client = ACPClient(backend, "plan", emit, read_only=True)
    options = [
        PermissionOption(option_id="yes", name="Yes", kind="allow_once"),
        PermissionOption(option_id="no", name="No", kind="reject_once"),
    ]
    with pytest.raises(RequestError):
        await client.write_text_file("s", "/workspace/a.txt", "x")
    edit = await client.request_permission("s", ToolCallUpdate(tool_call_id="e", kind="edit"), options)
    assert edit.outcome.option_id == "no"
    leave = await client.request_permission(
        "s", ToolCallUpdate(tool_call_id="m", kind="switch_mode", raw_input={"plan": "# Plan"}), options
    )
    assert leave.outcome.option_id == "no" and client.proposed_plan == "# Plan"
    unknown = await client.request_permission("s", ToolCallUpdate(tool_call_id="u"), options[:1])
    assert unknown.outcome.outcome == "cancelled"
    # Looking around stays possible in an isolated sandbox.
    command = await client.request_permission("s", ToolCallUpdate(tool_call_id="c", kind="execute"), options)
    assert command.outcome.option_id == "yes"
    assert [e["event"] for e in events].count("permission_refused") == 2
    assert [e["tool_call_id"] for e in events if e["event"] == "plan_submitted"] == ["m"]
    assert "write_refused" in [e["event"] for e in events]


async def test_local_discard_removes_worktree_and_branch(tmp_path):
    path = tmp_path / "repository"
    path.mkdir()
    await process(["git", "init", str(path)])
    (path / "a.txt").write_text("a", encoding="utf-8")
    await process(["git", "-C", str(path), "add", "."])
    await process(
        ["git", "-C", str(path), "-c", "user.name=T", "-c", "user.email=t@localhost", "commit", "-m", "a"]
    )
    source = Source(id="s", workflow="unused", repository=str(path))
    backend = LocalBackend(tmp_path / "data", Settings(), "a" * 16)
    workspace = await backend.prepare("plan-x", source, await source_sha(source))
    assert workspace.branch in (await process(["git", "-C", str(path), "branch"])).decode()
    await backend.discard("plan-x")
    assert not Path(workspace.path).exists()
    assert workspace.branch not in (await process(["git", "-C", str(path), "branch"])).decode()


def test_history_only(tmp_path):
    with TestClient(
        create_app(tmp_path, demo=True, token=TOKEN), headers={"Authorization": f"Bearer {TOKEN}"}
    ) as client:
        store = client.app.state.orchestrator.store
        old = dict(
            id="old",
            issue_id="demo:1",
            status="rejected",
            versions=[dict(number=i, content=str(i)) for i in (1, 2)],
        )
        store.put("plans", "old", old)
        url = "/api/v1/plans/old"
        assert client.get(url).json()["versions"] == old["versions"]
        assert client.get("/api/v1/plans?issue_id=demo:1").json() == [old]
        assert client.put(url, json={"content": "x"}).status_code == 405
        for action in ("validate", "publish", "revise", "cancel"):
            assert client.post(url + "/" + action).status_code in (404, 405)
        assert store.get("plans", "old") == old
