import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from dark_factory import execution
from dark_factory.config import Hooks
from dark_factory.domain import FactoryError
from dark_factory.execution import PodmanBackend
from dark_factory.instance import InstanceLock


def container_ops():
    path = Path(__file__).parents[1] / "src/dark_factory/runtime/container_ops.py"
    spec = importlib.util.spec_from_file_location("tested_container_ops", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_delegated_file_access_cannot_escape_workspace(tmp_path):
    module = container_ops()
    module.ROOT = tmp_path / "workspace"
    module.ROOT.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("private")
    with pytest.raises(ValueError):
        module.main({"op": "read", "path": str(outside)})
    with pytest.raises(ValueError):
        module.main({"op": "write", "path": str(module.ROOT / ".." / "secret.txt"), "content": "overwritten"})
    assert outside.read_text() == "private"
    module.main({"op": "write", "path": str(module.ROOT / "new.txt"), "content": "safe"})
    assert module.main({"op": "read", "path": str(module.ROOT / "new.txt")}) == {"content": "safe"}


def test_single_instance_lock_is_released_by_close(tmp_path):
    first, second = InstanceLock(tmp_path / "service.lock"), InstanceLock(tmp_path / "service.lock")
    first.acquire()
    try:
        with pytest.raises(Exception, match="Another Dark Factory"):
            second.acquire()
    finally:
        first.release()
    second.acquire()
    second.release()


def test_runtime_namespaces_and_protocol_command_are_isolated():
    first = PodmanBackend(namespace="a" * 16)
    second = PodmanBackend(namespace="b" * 16)
    assert first.command() != second.command()
    assert len(" ".join(first.command())) < 30000
    with pytest.raises(ValueError):
        PodmanBackend(namespace="../../escape")


@pytest.mark.sandbox
@pytest.mark.skipif(
    os.environ.get("DF_RUN_SANDBOX") != "1", reason="Set DF_RUN_SANDBOX=1 after provisioning Podman"
)
async def test_real_rootless_runtime_preflight():
    result = await PodmanBackend().doctor()
    assert result["rootless"] and result["cgroup_version"] == "v2"


def bridge(monkeypatch):
    # The bridge normally runs in Linux/WSL; emulate its UID when testing its RPC on Windows.
    if not hasattr(os, "getuid"):
        monkeypatch.setattr(os, "getuid", lambda: 1000, raising=False)
    path = Path(__file__).parents[1] / "src/dark_factory/runtime/bridge.py"
    spec = importlib.util.spec_from_file_location("tested_bridge", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_hook_rpc_timeout_follows_the_hook_timeout(monkeypatch):
    calls = []

    async def fake_process(args, *, input=None, timeout=120):
        calls.append(timeout)
        return json.dumps({"ok": True, "result": {"output": "ok"}}).encode()

    monkeypatch.setattr(execution, "process", fake_process)
    result = await PodmanBackend().hook("df-" + "0" * 32, "echo ok", 600000)
    assert result == {"output": "ok"}
    # A 10-minute hook must not be cut by the default 180 s RPC limit.
    assert calls == [600 + execution.HOOK_RPC_MARGIN]


async def test_hook_timeout_is_reported_as_such(monkeypatch):
    async def fake_process(args, *, input=None, timeout=120):
        return json.dumps({"ok": True, "result": {"timed_out": True, "output": ""}}).encode()

    monkeypatch.setattr(execution, "process", fake_process)
    with pytest.raises(FactoryError) as error:
        await PodmanBackend().hook("df-" + "0" * 32, "sleep 999", 1000)
    assert error.value.code == "hook_timeout"


def test_bridge_reports_hook_timeout_instead_of_failing(monkeypatch):
    module = bridge(monkeypatch)

    def expired(args, *, input=None, timeout=120):
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(module, "owned", lambda name: {})
    monkeypatch.setattr(module, "checked", expired)
    result = module.main({"op": "hook", "name": "df-" + "0" * 32, "script": "sleep 999", "timeout": 1})
    assert result == {"timed_out": True, "output": ""}


def test_hook_timeout_has_an_upper_bound():
    with pytest.raises(ValidationError):
        Hooks(timeout_ms=3600001)
    assert Hooks(timeout_ms=3600000).timeout_ms == 3600000


def test_skill_mount_only_allows_reads(tmp_path):
    ops = container_ops()
    ops.SKILLS = tmp_path
    file = tmp_path / "SKILL.md"
    file.write_text("test")
    assert ops.main(dict(op="read", path=str(file)))["content"] == "test"
    with pytest.raises(ValueError):
        ops.main(dict(op="write", path=str(file), content="changed"))


def test_podman_stages_and_removes_read_only_skills(monkeypatch, tmp_path):
    module = bridge(monkeypatch)
    module.ROOT = tmp_path / "workspaces"
    name = "df-" + "0" * 32
    module.workspace("task").mkdir()
    commands = []

    def checked(args, **kwargs):
        commands.append(args)
        return b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2"}}'

    monkeypatch.setattr(module, "checked", checked)
    monkeypatch.setattr(module, "owned", lambda name: {})
    key = ".claude/skills/test/SKILL.md"
    module.main(
        dict(
            op="start",
            name=name,
            key="task",
            profile=dict(image="fake", cpus=1, memory_mb=256, pids=64),
            skills={key: ["YWJj", False]},
        )
    )
    root = module.skill_root(name)
    assert (root / key).read_text() == "abc"
    assert any(str(root) + ":/df-skills:ro" in args for args in commands)
    module.main(dict(op="stop", name=name))
    assert not root.exists()
