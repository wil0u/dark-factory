import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dark_factory.demo import configure_demo
from dark_factory.domain import AgentProfile, FactoryError, Settings, Source
from dark_factory.execution import PodmanBackend, build_backend, process, source_sha
from dark_factory.local import LocalBackend, local_environment
from dark_factory.orchestrator import Orchestrator
from dark_factory.store import Store

AGENT = Path(__file__).with_name("local_acp_agent.py")


async def repository(path):
    path.mkdir(parents=True)
    await process(["git", "init", str(path)])
    (path / "tracked.txt").write_text("baseline\n", encoding="utf-8")
    await process(["git", "-C", str(path), "add", "."])
    await process(
        [
            "git",
            "-C",
            str(path),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@localhost",
            "commit",
            "-m",
            "base",
        ]
    )
    return Source(id="test", workflow="unused", repository=str(path))


async def wait_until(callback):
    async with asyncio.timeout(25):
        while not callback():
            await asyncio.sleep(0.05)


async def prepared(tmp_path):
    source = await repository(tmp_path / "source repo")
    backend = LocalBackend(tmp_path / "data", Settings(), "a" * 16)
    workspace = await backend.prepare("task", source, await source_sha(source))
    return source, backend, workspace


async def test_real_worktrees_share_history_and_keep_primary_index_and_files(tmp_path):
    source, backend, first = await prepared(tmp_path)
    root = Path(source.repository)
    (root / "tracked.txt").write_text("local dirty\n")
    await process(["git", "-C", str(root), "add", "tracked.txt"])
    index = (root / ".git/index").read_bytes()
    second = await backend.prepare("task2", source, first.base_sha)
    assert first.path != second.path and first.branch != second.branch
    assert (Path(first.path) / "tracked.txt").read_text() == "baseline\n"
    (Path(first.path) / "new.txt").write_text("first")
    (Path(second.path) / "new.txt").write_text("second")
    task_index = (
        (await backend.git(first.path, "rev-parse", "--path-format=absolute", "--git-path", "index"))
        .decode()
        .strip()
    )
    before = Path(task_index).read_bytes()
    await backend.start("first", first, AgentProfile(), {})
    try:
        result = await backend.collect("first", first, tmp_path / "exports")
        assert "new.txt" in result["files"]
        assert b"first" in (tmp_path / "exports/changes.patch").read_bytes()
        heads = await process(["git", "bundle", "list-heads", str(tmp_path / "exports/changes.bundle")])
        assert first.branch.encode() in heads and second.branch.encode() not in heads
        with pytest.raises(FactoryError, match="already running"):
            await backend.cleanup(first.key)
    finally:
        await backend.stop("first")
    assert Path(task_index).read_bytes() == before
    assert (root / ".git/index").read_bytes() == index
    assert (root / "tracked.txt").read_text() == "local dirty\n"
    await backend.cleanup(first.key)
    assert not Path(first.path).exists()
    assert first.branch.encode() in await backend.git(source.repository, "branch", "--list", first.branch)
    assert (Path(second.path) / "new.txt").read_text() == "second"


async def test_resume_after_backend_restart_and_reject_other_baseline_or_repository(tmp_path):
    source, backend, workspace = await prepared(tmp_path)
    (Path(workspace.path) / "pending.txt").write_text("keep")
    restarted = LocalBackend(tmp_path / "data", Settings(), "a" * 16)
    resumed = await restarted.prepare(workspace.key, source, workspace.base_sha)
    assert resumed.path == workspace.path and not resumed.created_now
    assert (Path(resumed.path) / "pending.txt").read_text() == "keep"
    other = await repository(tmp_path / "other")
    with pytest.raises(FactoryError, match="another task baseline"):
        await backend.prepare(workspace.key, other, await source_sha(other))
    with pytest.raises(FactoryError, match="another task baseline"):
        await backend.prepare(workspace.key, source, "0" * 40)


async def test_paths_and_metadata_cannot_target_another_worktree(tmp_path):
    _, backend, workspace = await prepared(tmp_path)
    await backend.start("run", workspace, AgentProfile(), {})
    try:
        with pytest.raises(FactoryError, match="inside"):
            await backend.file_or_terminal(
                "run", {"op": "write", "path": str(tmp_path / "outside"), "content": "no"}
            )
    finally:
        await backend.stop("run")
    metadata = backend.metadata_path(workspace.key)
    value = json.loads(metadata.read_text())
    value["path"] = str(tmp_path)
    metadata.write_text(json.dumps(value))
    with pytest.raises(FactoryError, match="ownership"):
        await backend.cleanup(workspace.key)
    assert Path(workspace.path).exists()


async def test_native_terminal_env_cwd_output_and_hooks(tmp_path, monkeypatch):
    _, backend, workspace = await prepared(tmp_path)
    monkeypatch.setenv("TRACKER_TEST_SECRET", "never inherit")
    await backend.start("run", workspace, AgentProfile(), {"MODEL_TEST_SECRET": "profile key"})
    try:
        terminal = await backend.file_or_terminal(
            "run",
            {
                "op": "terminal_create",
                "command": sys.executable,
                "args": [
                    "-c",
                    "import os; print(os.getcwd()); print(os.environ.get('MODEL_TEST_SECRET')); "
                    "print(os.environ.get('TRACKER_TEST_SECRET')); print(os.environ.get('EXTRA'))",
                ],
                "env": [{"name": "EXTRA", "value": "terminal value"}],
            },
        )
        proc = backend.names["run"]["terminals"][terminal["terminal_id"]]["proc"]
        await asyncio.wait_for(proc.wait(), 10)
        result = await backend.file_or_terminal("run", {"op": "terminal_output", **terminal})
        assert result["exit_status"] == {"exit_code": 0}, result
        assert workspace.path in result["output"] and "profile key" in result["output"]
        assert "None" in result["output"] and "terminal value" in result["output"]
        assert (await backend.hook("run", "printf 'hook works'", 10000))["output"] == "hook works"
        await backend.file_or_terminal("run", {"op": "terminal_release", **terminal})
    finally:
        await backend.stop("run")


async def test_timeouts_and_nonzero_commands_are_reported_without_losing_workspace(tmp_path):
    _, backend, workspace = await prepared(tmp_path)
    await backend.start("run", workspace, AgentProfile(), {})
    try:
        with pytest.raises(FactoryError) as error:
            await backend.hook("run", "sleep 120", 500)
        assert error.value.code == "hook_timeout"
        with pytest.raises(FactoryError, match="hook failed"):
            await backend.hook("run", "exit 7", 10000)
        terminal = await backend.file_or_terminal(
            "run",
            {
                "op": "terminal_create",
                "command": sys.executable,
                "args": ["-c", "raise SystemExit(7)"],
            },
        )
        await asyncio.wait_for(backend.names["run"]["terminals"][terminal["terminal_id"]]["proc"].wait(), 10)
        assert (await backend.file_or_terminal("run", {"op": "terminal_output", **terminal}))[
            "exit_status"
        ] == {"exit_code": 7}
    finally:
        await backend.stop("run")
    assert Path(workspace.path).exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows npm adapters use .cmd launchers")
async def test_windows_command_wrapper_with_spaces(tmp_path):
    _, backend, workspace = await prepared(tmp_path)
    wrapper = tmp_path / "agent wrapper.cmd"
    wrapper.write_text(
        f'@echo off\n"{sys.executable}" -c "import sys; print(sys.argv[1])" %*\n', encoding="utf-8"
    )
    await backend.start("run", workspace, AgentProfile(), {})
    try:
        terminal = await backend.file_or_terminal(
            "run",
            {
                "op": "terminal_create",
                "command": str(wrapper),
                "args": ["argument with spaces"],
            },
        )
        await asyncio.wait_for(backend.names["run"]["terminals"][terminal["terminal_id"]]["proc"].wait(), 10)
        result = await backend.file_or_terminal("run", {"op": "terminal_output", **terminal})
        assert result["exit_status"] == {"exit_code": 0}, result
        assert result["output"].strip() == "argument with spaces"
    finally:
        await backend.stop("run")


def alive(pid):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        api.OpenProcess.restype = wintypes.HANDLE
        api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = api.OpenProcess(0x00100000, False, pid)
        if not handle:
            return False
        try:
            return api.WaitForSingleObject(handle, 0) == 0x102
        finally:
            api.CloseHandle(handle)
    # A zombie still answers os.kill; /proc tells it apart. The process may exit between any
    # two checks, and /proc then raises instead of returning: that also means it is gone.
    try:
        if Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z":
            return False
    except FileNotFoundError:
        pass
    except ProcessLookupError:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


async def test_cancel_kills_descendants_and_keeps_other_task_running(tmp_path):
    source, backend, workspace = await prepared(tmp_path)
    second = await backend.prepare("other", source, workspace.base_sha)
    await backend.start("run", workspace, AgentProfile(), {})
    await backend.start("other", second, AgentProfile(), {})
    try:
        child = "import time; time.sleep(120)"
        code = (
            "import subprocess,sys,time; from pathlib import Path; "
            f"p=subprocess.Popen([sys.executable,'-c',{child!r}]); "
            "Path('pid.txt').write_text(str(p.pid)); time.sleep(120)"
        )
        await backend.file_or_terminal(
            "run", {"op": "terminal_create", "command": sys.executable, "args": ["-c", code]}
        )
        await backend.file_or_terminal(
            "other", {"op": "terminal_create", "command": sys.executable, "args": ["-c", code]}
        )
        paths = [Path(w.path) / "pid.txt" for w in (workspace, second)]
        await wait_until(lambda: all(p.exists() and p.read_text() for p in paths))
        first_pid, second_pid = [int(p.read_text()) for p in paths]
        await backend.quiesce("run")
        await wait_until(lambda: not alive(first_pid))
        assert alive(second_pid)
    finally:
        await backend.stop("run")
        await backend.stop("other")


async def test_service_crash_stops_supervisor_and_its_descendants(tmp_path):
    _, backend, workspace = await prepared(tmp_path)
    owner = tmp_path / "owner.py"
    gate = tmp_path / "crash"
    owner.write_text(
        "import asyncio, os, sys\nfrom pathlib import Path\n"
        "from dark_factory.domain import AgentProfile, Settings\n"
        "from dark_factory.local import LocalBackend\n"
        "async def main():\n"
        f"    backend = LocalBackend(Path({str(tmp_path / 'data')!r}), Settings(), {'a' * 16!r})\n"
        "    workspace = backend.read_workspace('task')\n"
        "    await backend.start('run', workspace, AgentProfile(), {})\n"
        '    command = "import os,time; from pathlib import Path; '
        "Path('pid.txt').write_text(str(os.getpid())); time.sleep(120)\"\n"
        "    await backend.spawn('run', [sys.executable, '-c', command])\n"
        f"    while not Path({str(gate)!r}).exists():\n        await asyncio.sleep(.05)\n"
        "    os._exit(41)\nasyncio.run(main())\n",
        encoding="utf-8",
    )
    proc = await asyncio.create_subprocess_exec(sys.executable, str(owner))
    pid_file = Path(workspace.path) / "pid.txt"
    try:
        await wait_until(lambda: pid_file.exists() and pid_file.read_text())
        pid = int(pid_file.read_text())
        assert alive(pid)
        gate.touch()
        assert await asyncio.wait_for(proc.wait(), 10) == 41
        await wait_until(lambda: not alive(pid))
    finally:
        gate.touch()
        if proc.returncode is None:
            proc.kill()
        await proc.wait()


async def native_engine(tmp_path, gate=None):
    store = Store(tmp_path / "data")
    await configure_demo(store)
    settings = store.settings()
    settings.profiles[0].command = [sys.executable, str(AGENT), *([str(gate)] if gate else [])]
    # Keep validation cross-platform and use the exact interpreter installed for this test.
    workflow_path = Path(settings.sources[0].source_config)
    workflow_path.write_text(
        workflow_path.read_text(encoding="utf-8").replace(
            "polling:",
            "validation:\n  - " + json.dumps([sys.executable, "-c", "print('validated')"]) + "\npolling:",
        ),
        encoding="utf-8",
    )
    store.save_settings(settings)
    engine = Orchestrator(store, demo=True)
    await engine.configure_sources()
    await engine.tick(force=True)
    return store, engine


async def test_two_real_acp_agents_parallel_resume_correction_and_terminal_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACKER_TEST_SECRET", "never inherit")
    gate = tmp_path / "continue"
    store, engine = await native_engine(tmp_path, gate)
    try:
        first, second = [await engine.decide(f"demo:{i}", "approve") for i in (1, 2)]
        await engine.tick()
        assert len(engine.running) == 2
        await wait_until(
            lambda: all(
                (r := store.get("runs", run["id"])).get("workspace")
                and (Path(r["workspace"]["path"]) / "result.txt").exists()
                for run in (first, second)
            )
        )
        gate.touch()
        await asyncio.wait_for(asyncio.gather(*list(engine.running.values())), 30)
        runs = [store.get("runs", r["id"]) for r in (first, second)]
        assert all(r["status"] == "awaiting_review" for r in runs), runs
        assert all(r["validations"][0]["exit_code"] == 0 for r in runs)
        assert all(any(e["event"] == "permission_allowed" for e in store.run_events(r["id"])) for r in runs)
        assert runs[0]["workspace"]["branch"] != runs[1]["workspace"]["branch"]
        corrected = await engine.decide("demo:1", "correct", "Keep working")
        assert corrected["workspace_key"] == first["workspace_key"]
        await engine.tick()
        await asyncio.wait_for(asyncio.gather(*list(engine.running.values())), 30)
        corrected = store.get("runs", corrected["id"])
        assert corrected["status"] == "awaiting_review", corrected
        await engine.decide("demo:1", "review")
        workspace = Path(corrected["workspace"]["path"])
        assert workspace.exists()  # Local review does not close the ticket.
        (workspace / "manual-after-review.txt").write_text("also export this")
        engine.sources["demo"]["adapter"].issues[0].state = "Done"
        await engine.tick(force=True)
        assert not workspace.exists()
        assert store.get("runs", corrected["id"])["workspace_removed"]
        assert (
            b"also export this"
            in (store.directory / "artifacts" / corrected["id"] / "changes.patch").read_bytes()
        )
        assert Path(runs[1]["workspace"]["path"]).exists()
    finally:
        await engine.close()
        store.close()


async def test_export_failure_preserves_worktree_at_ticket_closure(tmp_path, monkeypatch):
    store, engine = await native_engine(tmp_path)
    try:
        run = await engine.decide("demo:1", "approve")
        await engine.tick()
        await asyncio.wait_for(asyncio.gather(*list(engine.running.values())), 30)
        workspace = Path(store.get("runs", run["id"])["workspace"]["path"])

        async def fail(*args):
            raise OSError("export unavailable")

        monkeypatch.setattr(engine.backend, "collect", fail)
        engine.sources["demo"]["adapter"].issues[0].state = "Done"
        await engine.tick(force=True)
        assert workspace.exists()
        assert not store.get("runs", run["id"]).get("workspace_removed")
    finally:
        await engine.close()
        store.close()


async def test_modes_diagnostics_and_legacy_approvals(tmp_path, monkeypatch):
    settings = Settings.model_validate({})
    assert settings.execution_mode == "local"
    assert isinstance(build_backend(settings, tmp_path), LocalBackend)
    assert isinstance(
        build_backend(settings.model_copy(update={"execution_mode": "podman"}), tmp_path), PodmanBackend
    )
    settings.profiles = [AgentProfile(command=["missing-dark-factory-agent"])]
    backend = build_backend(settings, tmp_path)

    async def fail(*args, **kwargs):
        pytest.fail("Local mode must never invoke Podman/WSL")

    monkeypatch.setattr(PodmanBackend, "rpc", fail)
    result = await backend.doctor()
    assert result["execution_mode"] == "local" and not result["ready"]
    # Once sources exist, only the profiles they use decide readiness.
    repository = tmp_path / "repository"
    repository.mkdir()
    subprocess.run(["git", "init", "-q", str(repository)], check=True)
    workflow = tmp_path / "WORKFLOW.md"
    workflow.write_text(
        "---\ntracker:\n  kind: demo\n  active_states: [Ready]\n  terminal_states: [Done]\n---\n"
    )
    git_profile = AgentProfile(id="git", command=["git"])
    used = settings.model_copy(
        update={
            "profiles": [*settings.profiles, git_profile],
            "sources": [Source(id="s", workflow=str(workflow), repository=str(repository), profile="git")],
        }
    )
    result = await build_backend(used, tmp_path).doctor()
    assert result["ready"], result
    wrong_case = used.model_copy(
        update={"sources": [used.sources[0].model_copy(update={"base_ref": "MissingBranch"})]}
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "i",
        ],
        check=True,
    )
    subprocess.run(["git", "-C", str(repository), "branch", "missingbranch"], check=True)
    result = await build_backend(wrong_case, tmp_path).doctor()
    assert {"name": "s", "ready": False} in result["checks"]
    assert {
        "name": "dcode",
        "command": ["missing-dark-factory-agent"],
        "ready": False,
        "optional": True,
    } in result["checks"]
    store, engine = await native_engine(tmp_path / "legacy")
    try:
        run = await engine.decide("demo:1", "approve")
        run.pop("execution_mode")
        # A legacy non-demo run belongs to Podman, even when settings now default to local.
        engine.demo = False
        store.put("runs", run["id"], run)
        assert not engine.approval_matches(run, engine.sources["demo"]["adapter"].issues[0])
        await engine.decide("demo:1", "cancel")
        with pytest.raises(FactoryError, match="current mode"):
            await engine.decide("demo:1", "resume")
        new = await engine.decide("demo:1", "approve")
        assert new["execution_mode"] == "local" and new["workspace_key"] != run["workspace_key"]
    finally:
        await engine.close()
        store.close()


def test_environment_is_filtered(monkeypatch):
    monkeypatch.setenv("TRACKER_TEST_SECRET", "secret")
    assert "TRACKER_TEST_SECRET" not in local_environment()
    # claude-agent-acp finds its macOS Keychain login through $USER; LOGNAME stays out.
    monkeypatch.setenv("USER", "someone")
    monkeypatch.setenv("LOGNAME", "someone")
    environment = local_environment()
    assert environment["USER"] == "someone" and "LOGNAME" not in environment
    with pytest.raises(FactoryError, match="Invalid local"):
        local_environment({"BAD=NAME": "value"})


async def test_selected_skills_real_acp_transport(tmp_path):
    from dark_factory.agents import ACPSession
    from dark_factory.config import AgentConfig
    from dark_factory.domain import digest
    from dark_factory.skills import distribution, read_skill

    _, backend, workspace = await prepared(tmp_path)
    settings = Settings()
    for key in "ABC":
        directory = tmp_path / key
        directory.mkdir()
        (directory / "SKILL.md").write_text(key)
        (directory / "resource").write_text(key)
        settings.skills[key] = str(directory)
    approved = {k: digest(read_skill(v)) for k, v in settings.skills.items()}
    agent = AgentProfile(command=["codex-acp"], skills=["A", "B"])

    async def emit(value):
        pass

    for extra, expected in [(["B", "C"], "ABC"), ([], "AB"), ([], None)]:
        files = distribution(settings, agent, extra, approved)
        await backend.start("test", workspace, agent, {}, skills=files)
        root = Path(backend.skill_root("test"))
        command = [sys.executable, str(AGENT)] + (["--skills"] if expected else [])
        session = ACPSession(backend, "test", AgentProfile(command=command), AgentConfig(), emit)
        try:
            if expected:
                await session.start()
                assert await session.turn("Read skills") == expected
            else:
                with pytest.raises(FactoryError, match="additionalDirectories"):
                    await session.start()
        finally:
            await session.close()
            await backend.stop("test")
        assert not root.exists()
        assert not await backend.git(workspace.path, "status", "--porcelain")
