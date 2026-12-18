import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

from dark_factory.agents import ACPSession
from dark_factory.config import AgentConfig
from dark_factory.domain import AgentProfile


@pytest.mark.skipif(not os.environ.get("DF_FROZEN_EXE"), reason="Build the desktop and set DF_FROZEN_EXE")
async def test_frozen_local_supervisor_runs_real_acp_and_exports_worktree(tmp_path, monkeypatch):
    from test_local import prepared

    _, backend, workspace = await prepared(tmp_path)
    profile = AgentProfile(command=[sys.executable, str(Path(__file__).with_name("local_acp_agent.py"))])
    events = []

    async def emit(value):
        events.append(value)

    await backend.start("frozen", workspace, profile, {})
    session = ACPSession(backend, "frozen", profile, AgentConfig(), emit)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(sys, "frozen", True, raising=False)
            patch.setattr(sys, "executable", str(Path(os.environ["DF_FROZEN_EXE"]).resolve()))
            await session.start()
            assert "native task" in await session.turn("Implement the task")
            await session.close()
        await backend.quiesce("frozen")
        await backend.collect("frozen", workspace, tmp_path / "exports")
        assert b"native task" in (tmp_path / "exports/changes.patch").read_bytes()
        assert any(e["event"] == "permission_allowed" for e in events)
    finally:
        await session.close()
        await backend.stop("frozen")


@pytest.mark.skipif(not os.environ.get("DF_FROZEN_EXE"), reason="Build the desktop and set DF_FROZEN_EXE")
def test_frozen_backend_agent_and_artifact(tmp_path):
    executable = Path(os.environ["DF_FROZEN_EXE"]).resolve()
    assert executable.is_file()
    output = tmp_path / "server-output.txt"
    with output.open("wb") as stream:
        proc = subprocess.Popen(
            [str(executable), "serve", "--demo", "--data-dir", str(tmp_path / "data")],
            stdout=stream,
            stderr=stream,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    try:
        deadline = time.monotonic() + 40
        match = None
        while time.monotonic() < deadline:
            assert proc.poll() is None, output.read_text(errors="replace")
            match = re.search(
                r"http://127\.0\.0\.1:[0-9]+/#token=([^\s]+)", output.read_text(errors="replace")
            )
            if match:
                break
            time.sleep(0.2)
        assert match, "Frozen backend did not start"
        location = urlsplit(match.group(0))
        with httpx.Client(
            base_url=f"{location.scheme}://{location.netloc}",
            headers={"Authorization": "Bearer " + match.group(1)},
            timeout=10,
        ) as client:
            assert client.get("/").status_code == 200
            tickets = []
            while time.monotonic() < deadline:
                tickets = client.get("/api/v1/issues").json()
                if tickets:
                    break
                time.sleep(0.2)
            assert tickets
            authentication = client.get("/api/v1/sources/demo/authentication")
            assert authentication.status_code == 200
            assert authentication.json()["status"] == "unknown"
            assert authentication.json()["login_command"] is None
            result = client.post(f"/api/v1/issues/{tickets[0]['id']}/decision", json={"action": "approve"})
            assert result.status_code == 200, result.text
            run_id = result.json()["id"]
            deadline = time.monotonic() + 40
            run = {}
            while time.monotonic() < deadline:
                run = client.get(f"/api/v1/runs/{run_id}").json()
                if run["status"] in {"awaiting_review", "failed"}:
                    break
                time.sleep(0.2)
            assert run["status"] == "awaiting_review", run
            assert b"def greet" in client.get(f"/api/v1/runs/{run_id}/artifacts/changes.patch").content
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.mark.skipif(not os.environ.get("DF_FROZEN_GUI"), reason="Build the desktop and set DF_FROZEN_GUI")
@pytest.mark.parametrize("demo", [False, True])
def test_frozen_windowed_desktop_renders(tmp_path, demo):
    executable = Path(os.environ["DF_FROZEN_GUI"]).resolve()
    assert executable.is_file()
    output = tmp_path / "desktop-ready.json"
    proc = subprocess.Popen(
        [
            str(executable),
            "desktop",
            "--data-dir",
            str(tmp_path / "data"),
            "--smoke-test-output",
            str(output),
            *(["--demo"] if demo else []),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not output.exists():
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        assert output.is_file(), "The windowed executable did not report desktop startup"
        result = json.loads(output.read_text())
        assert result == {"ready": True, "desktop_rendered": True}, result
        assert proc.wait(timeout=20) == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
