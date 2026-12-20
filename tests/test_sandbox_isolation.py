"""Regression tests for the container isolation set up by runtime/bridge.py.

They record the podman commands the bridge would run, without Podman. A change that weakens
isolation (a removed flag, a host mount, a privilege) must fail here and be discussed in review.
"""

import importlib.util
import json
from pathlib import Path

import pytest

NAMESPACE = "0123456789abcdef"
NAME = "df-" + "a" * 32
PROFILE = {
    "image": "localhost/dark-factory-dcode:0.1.0",
    "memory_mb": 4096,
    "cpus": 2.0,
    "pids": 512,
}


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setenv("DARK_FACTORY_NAMESPACE", NAMESPACE)
    # These tests simulate the Linux bridge without starting Podman, including on Windows.
    monkeypatch.setattr("os.getuid", lambda: 1000, raising=False)
    path = Path(__file__).parents[1] / "src/dark_factory/runtime/bridge.py"
    spec = importlib.util.spec_from_file_location("isolation_bridge", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = tmp_path / "workspaces"
    (module.ROOT / "ticket-1").mkdir(parents=True)
    module.calls = []

    def checked(args, *, input=None, timeout=120):
        module.calls.append({"args": list(args), "input": input})
        if args[:2] == ["podman", "info"]:
            return json.dumps({"host": {"security": {"rootless": True}, "cgroupVersion": "v2"}}).encode()
        if args[:2] == ["podman", "inspect"]:
            labels = {"io.dark-factory.managed": "true", "io.dark-factory.owner": NAMESPACE}
            return json.dumps([{"Config": {"Labels": labels}}]).encode()
        if args[:3] == ["podman", "exec", "-i"] and "python3" in args:
            return b"{}"
        return b""

    monkeypatch.setattr(module, "checked", checked)
    return module


def start(bridge, env=None):
    bridge.main({"op": "start", "name": NAME, "key": "ticket-1", "profile": PROFILE, "env": env or {}})
    return next(call for call in bridge.calls if call["args"][:2] == ["podman", "create"])


def option_values(args, option):
    return [args[i + 1] for i, value in enumerate(args) if value == option]


def test_container_is_created_with_every_isolation_flag(bridge):
    args = start(bridge)["args"]
    for flag in (
        "--pull=never",
        "--userns=keep-id",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
    ):
        assert flag in args, f"isolation flag removed: {flag}"
    assert option_values(args, "--memory") == ["4096m"]
    assert option_values(args, "--cpus") == ["2.0"]
    assert option_values(args, "--pids-limit") == ["512"]


def test_container_gets_no_privilege_or_host_access(bridge):
    args = start(bridge)["args"]
    joined = " ".join(args)
    for forbidden in (
        "--privileged",
        "--cap-add",
        "--device",
        "--network=host",
        "--pid=host",
        "--ipc=host",
        "--uts=host",
        "--userns=host",
        "seccomp=unconfined",
        "label=disable",
        "apparmor=unconfined",
        "podman.sock",
        "docker.sock",
    ):
        assert forbidden not in joined, f"forbidden option present: {forbidden}"
    assert not any(value.startswith(("--network", "--net=")) for value in args)


def test_only_the_ticket_workspace_is_mounted_from_the_host(bridge):
    args = start(bridge)["args"]
    workspace = bridge.ROOT / "ticket-1"
    assert option_values(args, "--volume") == [f"{workspace}:/workspace:rw"]
    assert not any(value.startswith(("--volume=", "-v", "--mount")) for value in args)
    # Writable areas outside the workspace are size-limited tmpfs without setuid or devices.
    for mount in option_values(args, "--tmpfs"):
        assert "nosuid" in mount and "nodev" in mount and "size=" in mount


def test_container_is_labelled_for_this_instance_only(bridge):
    args = start(bridge)["args"]
    assert option_values(args, "--label") == [
        "io.dark-factory.managed=true",
        "io.dark-factory.owner=" + NAMESPACE,
    ]


def test_model_secrets_go_through_stdin_never_the_command_line(bridge):
    call = start(bridge, env={"ANTHROPIC_API_KEY": "sk-secret-value"})
    assert "sk-secret-value" not in " ".join(call["args"])
    assert option_values(call["args"], "--env-file") == ["/dev/stdin"]
    assert b"ANTHROPIC_API_KEY=sk-secret-value" in call["input"]


@pytest.mark.parametrize(
    "env",
    [
        {"KEY": "value\nINJECTED=1"},
        {"KEY": "value\rINJECTED=1"},
        {"BAD-NAME": "value"},
        {"1KEY": "value"},
    ],
)
def test_environment_injection_is_rejected(bridge, env):
    with pytest.raises(ValueError):
        start(bridge, env=env)
    assert not any(call["args"][:2] == ["podman", "create"] for call in bridge.calls)


def test_start_refuses_non_rootless_podman(bridge, monkeypatch):
    recorded = bridge.checked

    def rootful(args, *, input=None, timeout=120):
        if args[:2] == ["podman", "info"]:
            return json.dumps({"host": {"security": {"rootless": False}, "cgroupVersion": "v2"}}).encode()
        return recorded(args, input=input, timeout=timeout)

    monkeypatch.setattr(bridge, "checked", rootful)
    with pytest.raises(ValueError, match="Rootless"):
        start(bridge)


def test_commands_inside_the_container_run_without_extra_privileges(bridge):
    bridge.main({"op": "hook", "name": NAME, "script": "true", "timeout": 5})
    bridge.main({"op": "container_op", "name": NAME, "script": "pass", "data": {}})
    execs = [call["args"] for call in bridge.calls if call["args"][:2] == ["podman", "exec"]]
    assert len(execs) == 2
    for args in execs:
        assert "--privileged" not in args
        assert "--user" not in args and "-u" not in args
        assert not any(value.startswith("--cap-add") for value in args)


@pytest.mark.parametrize("op", ["stop", "quiesce", "hook", "container_op"])
def test_operations_refuse_containers_of_other_owners(bridge, monkeypatch, op):
    def foreign(args, *, input=None, timeout=120):
        if args[:2] == ["podman", "inspect"]:
            labels = {"io.dark-factory.managed": "true", "io.dark-factory.owner": "f" * 16}
            return json.dumps([{"Config": {"Labels": labels}}]).encode()
        raise AssertionError("no podman command may run on a foreign container")

    monkeypatch.setattr(bridge, "checked", foreign)
    with pytest.raises(ValueError, match="does not belong"):
        bridge.main({"op": op, "name": NAME, "script": "true", "timeout": 5, "data": {}})
