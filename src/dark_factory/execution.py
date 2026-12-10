from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import subprocess
import tempfile
from importlib.resources import files
from pathlib import Path

from .domain import AgentProfile, FactoryError, Source, Workspace

# Time left to the WSL/Podman round trip once a hook has reached its own timeout.
HOOK_RPC_MARGIN = 30


async def process(args, *, input=None, timeout=120):
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
    )
    try:
        stdout, _stderr = await asyncio.wait_for(proc.communicate(input), timeout)
    except BaseException:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
        raise
    if proc.returncode:
        raise FactoryError(
            "runtime_command_failed", "Runtime command failed; run doctor to check prerequisites"
        )
    return stdout


async def source_sha(source: Source) -> str:
    result = await process(
        [
            "git",
            "-C",
            source.repository,
            "rev-parse",
            "--verify",
            "--end-of-options",
            source.base_ref + "^{commit}",
        ]
    )
    return result.decode().strip()


class PodmanBackend:
    mode = "podman"
    isolated = True

    def __init__(self, distribution="DarkFactory", namespace="0000000000000000"):
        self.distribution = distribution
        if not re.fullmatch(r"[a-f0-9]{16}", namespace):
            raise ValueError("Invalid runtime namespace")
        bridge = files("dark_factory.runtime").joinpath("bridge.py").read_text(encoding="utf-8")
        self.code = (
            "import os,base64;os.environ['DARK_FACTORY_NAMESPACE']='"
            + namespace
            + "';exec(compile(base64.b64decode('"
            + base64.b64encode(bridge.encode()).decode()
            + "'),'<dark-factory-bridge>','exec'))"
        )
        self.ops = files("dark_factory.runtime").joinpath("container_ops.py").read_text(encoding="utf-8")

    def command(self):
        if os.name == "nt":
            return [
                "wsl.exe",
                "--distribution",
                self.distribution,
                "--user",
                "darkfactory",
                "--exec",
                "python3",
                "-c",
                self.code,
            ]
        return ["python3", "-c", self.code]

    async def rpc(self, op, *, rpc_timeout=180, **payload):
        try:
            raw = await process(
                self.command(), input=json.dumps({"op": op, **payload}).encode(), timeout=rpc_timeout
            )
            result = json.loads(raw)
        except (OSError, ValueError, TimeoutError, FactoryError) as exc:
            raise FactoryError(
                "sandbox_unavailable", "Isolated runtime failed; run dark-factory doctor"
            ) from exc
        if not result["ok"]:
            raise FactoryError("sandbox_error", result["error"])
        return result["result"]

    async def doctor(self):
        return {**await self.rpc("doctor"), "execution_mode": self.mode}

    async def resolve_image(self, image):
        return (await self.rpc("image", image=image))["id"]

    async def prepare(self, key: str, source: Source, sha: str) -> Workspace:
        with tempfile.TemporaryDirectory(prefix="df-bundle-") as temp:
            bundle = Path(temp) / "source.bundle"
            # --all retains the approved commit, including detached HEAD, without changing source refs.
            await process(
                [
                    "git",
                    "-C",
                    source.repository,
                    "-c",
                    "core.hooksPath=" + os.devnull,
                    "bundle",
                    "create",
                    str(bundle),
                    "--all",
                    "HEAD",
                ]
            )
            if bundle.stat().st_size > 128 * 1024 * 1024:
                raise FactoryError("repository_too_large", "Repository bundle exceeds 128 MiB")
            return Workspace.model_validate(
                await self.rpc(
                    "prepare", key=key, base_sha=sha, bundle=base64.b64encode(bundle.read_bytes()).decode()
                )
            )

    async def start(self, name: str, workspace: Workspace, profile: AgentProfile, env: dict):
        await self.rpc("start", name=name, key=workspace.key, profile=profile.model_dump(), env=env)

    def agent_command(self, name: str, profile: AgentProfile):
        payload = base64.b64encode(json.dumps({"name": name, "command": profile.command}).encode()).decode()
        return [*self.command(), "agent", payload]

    async def file_or_terminal(self, name: str, data: dict):
        return await self.rpc("container_op", name=name, script=self.ops, data=data)

    async def hook(self, name: str, script: str, timeout_ms: int):
        timeout = timeout_ms / 1000
        # The bridge enforces the hook's own timeout; the outer RPC only needs a margin on top of it.
        result = await self.rpc(
            "hook", name=name, script=script, timeout=timeout, rpc_timeout=timeout + HOOK_RPC_MARGIN
        )
        if result.get("timed_out"):
            raise FactoryError("hook_timeout", f"Hook exceeded its {timeout:g} s timeout")
        return result

    async def stop(self, name: str):
        await self.rpc("stop", name=name)

    async def quiesce(self, name: str):
        await self.rpc("quiesce", name=name)

    async def collect(self, name: str, workspace: Workspace, directory: Path) -> dict:
        result = await self.file_or_terminal(name, {"op": "collect", "base_sha": workspace.base_sha})
        directory.mkdir(parents=True, exist_ok=True)
        for field, filename in [("patch", "changes.patch"), ("bundle", "changes.bundle")]:
            (directory / filename).write_bytes(base64.b64decode(result.pop(field)))
        (directory / "manifest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result

    async def cleanup(self, key: str):
        await self.rpc("remove", key=key)

    async def reap(self):
        return await self.rpc("reap")


def build_backend(settings, directory):
    from .domain import digest
    from .local import LocalBackend

    namespace = digest(str(directory.resolve()))[:16]
    if settings.execution_mode == "local":
        return LocalBackend(directory, settings, namespace)
    return PodmanBackend(settings.distribution, namespace)
