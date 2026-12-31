"""Trusted stdlib-only WSL/Podman bridge. stdout is JSON RPC or raw ACP, never logs."""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NAMESPACE = os.environ.get("DARK_FACTORY_NAMESPACE", "0000000000000000")
if not re.fullmatch(r"[a-f0-9]{16}", NAMESPACE):
    raise ValueError("Invalid runtime namespace")
ROOT = Path.home() / ".local/share/dark-factory/workspaces" / NAMESPACE
os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=" + os.environ["XDG_RUNTIME_DIR"] + "/bus")
MAX_BUNDLE = 128 * 1024 * 1024


def checked(args, *, input=None, timeout=120):
    result = subprocess.run(
        args, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout
    )
    if result.returncode:
        # Raw CLI output can contain credentials. Return a fixed error here.
        raise ValueError(f"Runtime command failed ({Path(args[0]).name}, exit {result.returncode})")
    return result.stdout


def workspace(key):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,140}", key) or key in {".", ".."}:
        raise ValueError("Invalid workspace key")
    ROOT.mkdir(parents=True, exist_ok=True)
    target = ROOT / key
    if target.is_symlink() or not target.resolve().is_relative_to(ROOT.resolve()) or target == ROOT:
        raise ValueError("Workspace escapes root")
    return target


def container_name(value):
    if not re.fullmatch(r"df-[a-f0-9]{32}", value):
        raise ValueError("Invalid container ID")
    return value


def owned(name):
    name = container_name(name)
    item = json.loads(checked(["podman", "inspect", name]))[0]
    labels = item.get("Config", {}).get("Labels", {})
    if labels.get("io.dark-factory.managed") != "true" or labels.get("io.dark-factory.owner") != NAMESPACE:
        raise ValueError("Container does not belong to Dark Factory")
    return item


def git(path, *args):
    return checked(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.pager=cat",
            "-C",
            str(path),
            *args,
        ]
    )


def skill_root(name):
    return ROOT.parent / ("skills-" + NAMESPACE) / container_name(name)


def main(data):
    op = data["op"]
    if op == "doctor":
        info = json.loads(checked(["podman", "info", "--format", "json"]))
        host = info.get("host", {})
        if not host.get("security", {}).get("rootless") or host.get("cgroupVersion") != "v2":
            raise ValueError("Rootless Podman with cgroups v2 is required")
        return {"ready": True, "rootless": True, "cgroup_version": "v2", "root": str(ROOT)}
    if op == "reap":
        # Called only by the single desktop/backend owner after restart.
        names = (
            checked(
                [
                    "podman",
                    "ps",
                    "-a",
                    "--filter",
                    "label=io.dark-factory.managed=true",
                    "--filter",
                    "label=io.dark-factory.owner=" + NAMESPACE,
                    "--format",
                    "{{.Names}}",
                ]
            )
            .decode()
            .splitlines()
        )
        for name in names:
            checked(["podman", "rm", "-f", container_name(name)])
        shutil.rmtree(ROOT.parent / ("skills-" + NAMESPACE), ignore_errors=True)
        return {"removed": len(names)}
    if op == "image":
        identifier = (
            checked(["podman", "image", "inspect", "--format", "{{.Id}}", data["image"]]).decode().strip()
        )
        if not re.fullmatch(r"(?:sha256:)?[a-f0-9]{64}", identifier):
            raise ValueError("Invalid image ID")
        return {"id": identifier}
    if op == "prepare":
        target = workspace(data["key"])
        created = not target.exists()
        if created:
            bundle = base64.b64decode(data["bundle"], validate=True)
            if len(bundle) > MAX_BUNDLE:
                raise ValueError("Repository bundle exceeds 128 MiB")
            with tempfile.TemporaryDirectory() as temp:
                bundle_path = Path(temp) / "source.bundle"
                bundle_path.write_bytes(bundle)
                checked(
                    [
                        "git",
                        "-c",
                        "core.hooksPath=/dev/null",
                        "clone",
                        "--no-checkout",
                        str(bundle_path),
                        str(target),
                    ]
                )
                git(target, "checkout", "-b", "dark-factory/" + data["key"], data["base_sha"])
                git(target, "remote", "remove", "origin")
            metadata = target.parent / (target.name + ".json")
            metadata.write_text(json.dumps({"base_sha": data["base_sha"]}))
        else:
            metadata = json.loads((target.parent / (target.name + ".json")).read_text())
            if metadata["base_sha"] != data["base_sha"]:
                raise ValueError(
                    "Workspace belongs to a different base commit; archive it before a new baseline"
                )
        return {
            "key": data["key"],
            "path": "/workspace",
            "base_sha": data["base_sha"],
            "created_now": created,
        }
    if op == "remove":
        target = workspace(data["key"])
        if target.exists():
            shutil.rmtree(target)
        (target.parent / (target.name + ".json")).unlink(missing_ok=True)
        return {}
    if op == "start":
        main({"op": "doctor"})
        name, target = container_name(data["name"]), workspace(data["key"])
        if not target.is_dir():
            raise ValueError("Workspace is missing")
        profile = data["profile"]
        # Never pull an unexpected image at dispatch; images must be installed explicitly.
        checked(["podman", "image", "exists", profile["image"]])
        args = [
            "podman",
            "create",
            "--pull=never",
            "--name",
            name,
            "--label",
            "io.dark-factory.managed=true",
            "--label",
            "io.dark-factory.owner=" + NAMESPACE,
            "--userns=keep-id",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--read-only",
            "--memory",
            str(profile["memory_mb"]) + "m",
            "--cpus",
            str(profile["cpus"]),
            "--pids-limit",
            str(profile["pids"]),
            "--workdir",
            "/workspace",
            "--volume",
            str(target) + ":/workspace:rw",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=512m",
            "--tmpfs",
            "/home/agent:rw,nosuid,nodev,size=512m,mode=1777",
            "--env",
            "HOME=/home/agent",
            "--env-file",
            "/dev/stdin",
            "--entrypoint",
            "sleep",
            profile["image"],
            "infinity",
        ]
        lines = []
        for key, value in data.get("env", {}).items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or any(c in value for c in "\r\n\0"):
                raise ValueError("Invalid model environment variable")
            lines.append(key + "=" + value)
        root = skill_root(name)
        try:
            if data.get("skills"):
                root.mkdir(mode=0o700, parents=True)
                for key, (content, executable) in data["skills"].items():
                    target = root / key
                    if not target.resolve().is_relative_to(root.resolve()) or Path(key).is_absolute():
                        raise ValueError("Invalid skill path")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(base64.b64decode(content))
                    if executable:
                        target.chmod(0o700)
                args[2:2] = ["--volume", str(root) + ":/df-skills:ro"]
            checked(args, input=("\n".join(lines) + "\n").encode())
            checked(["podman", "start", name])
        except Exception:
            shutil.rmtree(root, ignore_errors=True)
            raise
        return {"name": name}
    if op == "stop":
        owned(data["name"])
        checked(["podman", "rm", "--force", data["name"]])
        shutil.rmtree(skill_root(data["name"]), ignore_errors=True)
        return {}
    if op == "quiesce":
        owned(data["name"])
        checked(["podman", "stop", "--time", "2", data["name"]])
        checked(["podman", "start", data["name"]])
        return {}
    if op == "container_op":
        owned(data["name"])
        return json.loads(
            checked(
                ["podman", "exec", "-i", data["name"], "python3", "-c", data["script"]],
                input=json.dumps(data["data"]).encode(),
            )
        )
    if op == "hook":
        owned(data["name"])
        try:
            output = checked(
                ["podman", "exec", "-i", "-w", "/workspace", data["name"], "bash", "-s"],
                input=data["script"].encode(),
                timeout=data["timeout"],
            )
        except subprocess.TimeoutExpired:
            # The caller stops or restarts the container afterwards, which ends the hook's processes.
            return {"timed_out": True, "output": ""}
        return {"output": output[:65536].decode(errors="replace")}
    raise ValueError("Unknown runtime operation")


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "agent":
            payload = json.loads(base64.b64decode(sys.argv[2]))
            owned(payload["name"])
            os.execvp(
                "podman", ["podman", "exec", "-i", "-w", "/workspace", payload["name"], *payload["command"]]
            )
        data = json.loads(sys.stdin.buffer.read(MAX_BUNDLE * 2))
        print(json.dumps({"ok": True, "result": main(data)}))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
