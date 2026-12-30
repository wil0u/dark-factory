import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from test_local import prepared

from dark_factory import worktrees
from dark_factory.api import create_app
from dark_factory.domain import Issue
from dark_factory.orchestrator import Orchestrator


def test_windows_detects_the_native_editor_behind_code_cmd(tmp_path, monkeypatch):
    bin_dir = tmp_path / "custom install" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "code.cmd").touch()
    (tmp_path / "explorer.exe").touch()
    (bin_dir / "zed.exe").touch()
    monkeypatch.setattr(worktrees, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(
        worktrees,
        "os",
        SimpleNamespace(environ={"SystemRoot": str(tmp_path)}, get_exec_path=lambda: [str(bin_dir)]),
    )
    assert "vscode" not in worktrees.launchers()
    code = bin_dir.parent / "Code.exe"
    code.touch()
    assert worktrees.launchers() == {
        "folder": str(tmp_path / "explorer.exe"),
        "vscode": str(code),
        "zed": str(bin_dir / "zed.exe"),
    }


@pytest.mark.parametrize("platform,folder", [("darwin", "open"), ("linux", "xdg-open")])
def test_posix_launchers(platform, folder, monkeypatch):
    monkeypatch.setattr(worktrees, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(worktrees.shutil, "which", lambda name: None if name == "zed" else "/bin/" + name)
    assert worktrees.launchers() == {"folder": "/bin/" + folder, "vscode": "/bin/code", "zed": "/bin/zeditor"}


@pytest.fixture
async def desktop(tmp_path, monkeypatch):
    _, backend, workspace = await prepared(tmp_path / "folder with spaces")
    run = {
        "id": "test",
        "execution_mode": "local",
        "workspace_key": workspace.key,
        "workspace": workspace.model_dump() | {"created_now": False},
    }

    def factory(store):
        store.put("runs", "test", run)
        return Orchestrator(store, backend=backend)

    app = create_app(tmp_path / "db", token="test", factory=factory, start_loop=False)
    monkeypatch.setattr(worktrees, "launchers", lambda: {"folder": "explorer", "vscode": "Code"})
    launch = AsyncMock()
    monkeypatch.setattr(worktrees, "launch", launch)
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        yield client, app.state.orchestrator.store, run, launch


ENDPOINT = "/api/v1/runs/test/open-worktree"


async def test_open_owned_workspace(desktop):
    client, store, run, launch = desktop
    data = client.get("/api/v1/runs/test").json()
    assert data["worktree_targets"] == ["folder", "vscode"]
    assert "worktree_targets" not in store.get("runs", "test")
    for target, command in [("folder", "explorer"), ("vscode", "Code")]:
        assert client.post(ENDPOINT, json={"target": target}).status_code == 204
        launch.assert_awaited_with(command, run["workspace"]["path"])
    launch.side_effect = OSError("private details")
    response = client.post(ENDPOINT, json={"target": "vscode"})
    assert response.json()["error"]["code"] == "open_failed" and "private details" not in response.text


async def test_open_requires_a_known_target_and_valid_workspace(desktop):
    client, store, run, launch = desktop
    folder = {"target": "folder"}
    assert client.post(ENDPOINT, json=folder, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post(ENDPOINT.replace("test/", "missing/"), json=folder).status_code == 404
    assert client.post(ENDPOINT, json=folder | {"path": "/tmp"}).status_code == 422
    assert client.post(ENDPOINT, json={"target": "cmd"}).status_code == 422
    assert client.post(ENDPOINT, json={"target": "zed"}).json()["error"]["code"] == "launcher_unavailable"
    for update in (
        {"execution_mode": "podman"},
        {"execution_mode": "demo"},
        {"workspace_removed": True},
        {"workspace": None},
    ):
        store.put("runs", "test", run | update)
        assert "worktree_targets" not in client.get("/api/v1/runs/test").json()
        assert client.post(ENDPOINT, json=folder).json()["error"]["code"] == "workspace_unavailable"
    store.put("runs", "test", run | {"workspace": run["workspace"] | {"path": "/elsewhere"}})
    assert client.post(ENDPOINT, json=folder).json()["error"]["code"] == "invalid_workspace"
    store.put("runs", "test", run)
    Path(run["workspace"]["path"], ".git").unlink()
    assert client.post(ENDPOINT, json=folder).json()["error"]["code"] == "invalid_workspace"
    launch.assert_not_awaited()


async def test_launcher_passes_one_path_argument_without_a_shell(monkeypatch):
    start = AsyncMock()
    start.return_value.wait.return_value = 0
    monkeypatch.setenv("ELECTRON_RUN_AS_NODE", "1")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    await worktrees.launch("editor", "/work trees/a & b")
    assert start.await_args.args == ("editor", "/work trees/a & b")
    assert not start.await_args.kwargs.get("shell")
    assert "ELECTRON_RUN_AS_NODE" not in start.await_args.kwargs["env"]
    start.return_value.wait.return_value = 1
    with pytest.raises(OSError):
        await worktrees.launch("editor", "/folder")


async def test_refresh_worktree_and_review_external_edits(desktop):
    client, store, run, _ = desktop
    issue = Issue(id="t", identifier="T", title="Review", state="Active", dispatchable=True)
    item = {"id": issue.id, "issue": issue.model_dump(), "status": "awaiting_review", "run_id": run["id"]}
    store.put("issues", issue.id, item)
    run.update(issue_id=issue.id, status="awaiting_review", final_message="Original")
    store.put("runs", "test", run)
    root = Path(run["workspace"]["path"])
    refresh = "/api/v1/runs/test/refresh-worktree"
    review = "/api/v1/issues/t/decision"
    assert client.post(refresh).json()["changed"]
    assert not client.post(refresh).json()["changed"]
    status = "/api/v1/runs/test/worktree-status"
    assert client.get(status).json() == {"stale": False}
    before = store.run_with_events("test")
    (root / "manual.txt").write_text("External edit")
    assert client.get(status).json() == {"stale": True}
    assert store.run_with_events("test") == before
    assert "External edit" not in client.get("/api/v1/runs/test/diff").json()["text"]
    stale = client.post(review, json={"action": "review"})
    assert stale.json()["error"]["code"] == "worktree_outdated"
    assert store.get("issues", issue.id)["status"] == "awaiting_review"
    assert client.post(refresh).json()["changed"]
    assert client.get(status).json() == {"stale": False}
    assert "External edit" in client.get("/api/v1/runs/test/diff").json()["text"]
    assert client.get("/api/v1/runs/test/artifacts/changes.bundle").status_code == 200
    assert store.get("runs", "test")["final_message"] == "Original"
    assert client.post(review, json={"action": "review"}).json()["status"] == "reviewed"
    assert not client.post(refresh).json()["changed"]
    assert store.get("issues", issue.id)["status"] == "reviewed"
    backend = client.app.state.orchestrator.backend_for(run)
    await backend.git(
        root,
        "-c",
        "user.name=test",
        "-c",
        "user.email=t@example.org",
        "commit",
        "--allow-empty",
        "-m",
        "New history",
    )
    assert client.get(status).json() == {"stale": True}
    assert client.post(refresh).json()["changed"]
    assert store.get("issues", issue.id)["status"] == "awaiting_review"
    store.put("runs", "test", run | {"status": "running"})
    assert client.get(status).json()["error"]["code"] == "not_reviewable"
    assert client.post(refresh).json()["error"]["code"] == "not_reviewable"
    store.put("runs", "test", run)
    store.put("issues", issue.id, item | {"run_id": "new"})
    assert client.get(status).json()["error"]["code"] == "not_reviewable"
    assert client.post(refresh).json()["error"]["code"] == "not_reviewable"


def test_report_limits_and_links(tmp_path, monkeypatch):
    from dark_factory.runtime import container_ops as ops

    root = tmp_path / "report"
    root.mkdir()
    (root / "index").write_text("ok")
    (root / "out").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        ops.document(tmp_path, "report", "index")
    (root / "out").unlink()
    with pytest.raises(ValueError):
        ops.document(tmp_path, "report", "missing")
    monkeypatch.setattr(ops, "DOCUMENT_BYTES", 1)
    with pytest.raises(ValueError):
        ops.document(tmp_path, "report", "index")
    monkeypatch.setattr(ops, "DOCUMENT_FILES", 0)
    with pytest.raises(ValueError):
        ops.document(tmp_path, "report/index", None)
