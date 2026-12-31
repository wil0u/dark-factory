from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import uuid
from importlib.resources import files
from pathlib import Path

from .domain import FactoryError, Workspace, digest
from .execution import packaged_cli

LIMIT = 10 * 1024 * 1024
ARTIFACT_LIMIT = 128 * 1024 * 1024


def local_environment(extra=None):
    allowed = {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "COMSPEC",
        "PATHEXT",
        "LANG",
        "HOME",
        # macOS: claude-agent-acp reads its claude.ai login from the Keychain entry of $USER.
        "USER",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "SYSTEMDRIVE",
        "HOMEDRIVE",
        "HOMEPATH",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    for key, value in (extra or {}).items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or "\0" in value:
            raise FactoryError("invalid_environment", "Invalid local environment variable")
        env[key] = value
    return env


def bash_command():
    if os.name == "nt":
        git = shutil.which("git")
        if git:
            root = Path(git).resolve().parent.parent
            for candidate in (root / "bin/bash.exe", root / "usr/bin/bash.exe"):
                if candidate.is_file():
                    return str(candidate)
    else:
        bash = shutil.which("bash")
        if bash:
            return bash
    raise FactoryError("bash_not_found", "Hooks require Git Bash on Windows or Bash on Linux")


class LocalBackend:
    mode = "local"
    isolated = False
    allow_permissions = True

    def __init__(self, directory, settings, namespace):
        self.root = (Path(directory) / "worktrees").resolve()
        self.settings, self.namespace = settings, namespace
        self.names = {}
        self.locks = {}

    async def git(self, repository, *args, env=None):
        proc = await asyncio.create_subprocess_exec(
            "git",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.pager=cat",
            "-C",
            str(repository),
            *args,
            env=env or local_environment(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), 120)
        except BaseException:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            raise
        if proc.returncode:
            raise FactoryError(
                "git_command_failed", "Git operation failed; check repository and worktree state"
            )
        return stdout

    def metadata_path(self, key):
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,140}", key) or key in {".", ".."}:
            raise FactoryError("invalid_workspace", "Invalid workspace key")
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root / (key + ".json")

    def read_workspace(self, key):
        value = Workspace.model_validate_json(self.metadata_path(key).read_text(encoding="utf-8"))
        expected = self.root / digest(value.repository)[:16] / key
        path = Path(value.path)
        if (
            value.key != key
            or not value.repository
            or not value.branch
            or path != expected
            or path.is_symlink()
            or path.resolve() != expected
            or not path.is_relative_to(self.root)
            or path == self.root
        ):
            raise FactoryError("invalid_workspace", "Workspace ownership or path does not match")
        return value

    async def verify(self, workspace):
        path = Path(workspace.path)
        common = (
            (await self.git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).decode().strip()
        )
        branch = (await self.git(path, "symbolic-ref", "--short", "HEAD")).decode().strip()
        if str(Path(common).resolve()) != workspace.repository or branch != workspace.branch:
            raise FactoryError("workspace_changed", "Workspace repository or branch changed")
        # A task may commit, but must retain its approved baseline.
        await self.git(path, "merge-base", "--is-ancestor", workspace.base_sha, "HEAD")

    async def prepare(self, key, source, sha):
        common = await self.git(source.repository, "rev-parse", "--path-format=absolute", "--git-common-dir")
        repository = str(Path(common.decode().strip()).resolve())
        lock = self.locks.setdefault(repository, asyncio.Lock())
        async with lock:
            metadata = self.metadata_path(key)
            if metadata.exists():
                workspace = self.read_workspace(key)
                if workspace.repository != repository or workspace.base_sha != sha:
                    raise FactoryError("workspace_changed", "Workspace belongs to another task baseline")
                await self.verify(workspace)
                return workspace.model_copy(update={"created_now": False})
            path = self.root / digest(repository)[:16] / key
            if path.exists() or path.is_symlink():
                raise FactoryError("workspace_exists", "An unmanaged path occupies the workspace")
            path.parent.mkdir(parents=True, exist_ok=True)
            workspace = Workspace(
                key=key,
                path=str(path),
                repository=repository,
                base_sha=sha,
                branch=f"dark-factory/{self.namespace}/{key}",
                created_now=True,
            )
            # Record ownership before starting Git so interrupted preparation can be recovered safely.
            metadata.write_text(workspace.model_dump_json(), encoding="utf-8")
            await self.git(repository, "worktree", "add", "-b", workspace.branch, str(path), sha)
            return workspace

    async def doctor(self):
        checks = []
        git = shutil.which("git")
        checks.append({"name": "git", "ready": bool(git)})
        used = self.settings.used_profiles
        for profile in self.settings.profiles:
            check = {
                "name": profile.id,
                "command": profile.command,
                "ready": bool(shutil.which(profile.command[0])),
            }
            # A profile no source uses is reported without blocking readiness.
            if used and profile.id not in used:
                check["optional"] = True
            checks.append(check)
            for server in profile.mcp_servers:
                # A missing MCP server is left out of the session, it does not block the run.
                checks.append(
                    {
                        "name": f"{profile.id} · MCP {server.name}",
                        "kind": "mcp",
                        "command": [server.command, *server.args],
                        "ready": bool(shutil.which(server.command)) and profile.forwards_mcp,
                        "optional": True,
                        **({} if profile.forwards_mcp else {"detail": "agent_ignores_mcp"}),
                    }
                )
        for source in self.settings.sources:
            try:
                await self.git(source.repository, "rev-parse", "--git-common-dir")
                from .sources import verify_ref_case

                await asyncio.to_thread(verify_ref_case, git, Path(source.repository), source.base_ref)
                from .config import Workflow

                hooks = Workflow(Path(source.source_config)).config.hooks
                if any((hooks.after_create, hooks.before_run, hooks.after_run, hooks.before_remove)):
                    bash_command()
                checks.append({"name": source.id, "ready": True})
            except Exception:
                checks.append({"name": source.id, "ready": False})
        ready = all(c["ready"] for c in checks if not c.get("optional"))
        return {"ready": ready, "execution_mode": self.mode, "checks": checks}

    async def start(self, name, workspace, profile, env, *, skills=None):
        owned = self.read_workspace(workspace.key)
        await self.verify(owned)
        if any(s["workspace"].key == owned.key for s in self.names.values()):
            raise FactoryError("workspace_active", "Workspace is already running")
        self.names[name] = {
            "workspace": owned,
            "env": local_environment(env),
            "processes": [],
            "terminals": {},
        }

        if skills:
            temp = tempfile.TemporaryDirectory(prefix="df-skills-")
            self.names[name]["skills"] = temp
            for key, (content, executable) in skills.items():
                target = Path(temp.name) / key
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(base64.b64decode(content))
                if executable:
                    target.chmod(0o700)

    def skill_root(self, name):
        temp = self.names[name].get("skills")
        return temp.name if temp else None

    def workspace_path(self, name):
        return self.names[name]["workspace"].path

    def mcp_command(self, name, command):
        """Absolute path of an MCP server command, searched in the agent's PATH; None if missing."""
        return shutil.which(command, path=self.names[name]["env"].get("PATH"))

    async def spawn(self, name, command, **kwargs):
        state = self.names[name]
        env = kwargs.pop("env", state["env"])
        executable = shutil.which(command[0], path=env.get("PATH"))
        if not executable:
            raise FactoryError("agent_not_found", "Local executable is missing; run doctor")
        command = [executable, *command[1:]]
        payload = base64.b64encode(
            json.dumps({"command": command, "owner_pid": os.getpid()}).encode()
        ).decode()
        if getattr(sys, "frozen", False):
            helper = packaged_cli()
            launcher = [str(helper), "--local-process", payload]
        else:
            # Bypass Windows venv redirector.exe: the tracked PID must be the supervisor itself.
            helper = files("dark_factory.runtime").joinpath("local_process.py")
            launcher = [getattr(sys, "_base_executable", sys.executable), str(helper), payload]
        proc = await asyncio.create_subprocess_exec(
            *launcher,
            cwd=kwargs.pop("cwd", self.workspace_path(name)),
            env=env,
            **(
                {"creationflags": subprocess.CREATE_NO_WINDOW}
                if os.name == "nt"
                else {"start_new_session": True}
            ),
            **kwargs,
        )
        state["processes"].append(proc)
        return proc

    async def spawn_agent(self, name, profile):
        return await self.spawn(
            name,
            profile.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=LIMIT,
        )

    async def kill(self, proc):
        if getattr(proc, "_df_stopped", False):
            return
        if os.name != "nt":
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
        elif proc.returncode is None:
            proc.kill()  # Closing the supervisor's job kills its entire process tree.
        await proc.wait()
        proc._df_stopped = True

    async def quiesce(self, name):
        for proc in self.names[name]["processes"]:
            await self.kill(proc)
        self.names[name]["processes"].clear()

    async def stop(self, name):
        if name not in self.names:
            return
        await self.quiesce(name)
        for terminal in self.names[name]["terminals"].values():
            terminal["log"].close()
            terminal["temp"].cleanup()
        if temp := self.names[name].get("skills"):
            temp.cleanup()
        self.names.pop(name)

    def confined(self, name, value=None):
        root = Path(self.workspace_path(name)).resolve()
        path = Path(value) if value else root
        if not path.is_absolute() or not path.resolve().is_relative_to(root):
            raise FactoryError("path_outside_workspace", "Path must be inside the task worktree")
        return path.resolve()

    async def file_or_terminal(self, name, data):
        state, op = self.names[name], data["op"]
        if op in {"read", "write"}:
            root = self.skill_root(name)
            path = Path(data["path"])
            if not (op == "read" and root and path.is_absolute() and path.resolve().is_relative_to(root)):
                path = self.confined(name, data["path"])
            if op == "read":
                if path.stat().st_size > LIMIT:
                    raise ValueError("File exceeds 10 MiB")
                lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
                start = max(0, (data.get("line") or 1) - 1)
                end = start + data["limit"] if data.get("limit") is not None else None
                return {"content": "".join(lines[start:end])}
            if len(data["content"].encode()) > LIMIT:
                raise ValueError("File exceeds 10 MiB")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data["content"], encoding="utf-8")
            return {}
        if op == "terminal_create":
            identifier = uuid.uuid4().hex
            temp = tempfile.TemporaryDirectory(prefix="df-terminal-")
            path = Path(temp.name) / "output.log"
            log = path.open("wb")
            extra = {v["name"]: v["value"] for v in data.get("env") or []}
            env = {**local_environment(extra), **state["env"], **extra}
            try:
                proc = await self.spawn(
                    name,
                    [data["command"], *(data.get("args") or [])],
                    cwd=str(self.confined(name, data.get("cwd"))),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                )
            except BaseException:
                log.close()
                temp.cleanup()
                raise
            state["terminals"][identifier] = {"proc": proc, "log": log, "temp": temp, "path": path}
            return {"terminal_id": identifier}
        terminal = state["terminals"][data["terminal_id"]]
        proc, log = terminal["proc"], terminal["log"]
        if op == "terminal_output":
            limit = max(1, min(data.get("output_byte_limit") or LIMIT, LIMIT))
            with terminal["path"].open("rb") as stream:
                output = stream.read(limit + 1)
            return {
                "output": output[:limit].decode(errors="replace"),
                "truncated": len(output) > limit,
                "exit_status": {"exit_code": proc.returncode} if proc.returncode is not None else None,
            }
        if op in {"terminal_kill", "terminal_release"}:
            await self.kill(proc)
            if op == "terminal_release":
                state["terminals"].pop(data["terminal_id"])
                log.close()
                terminal["temp"].cleanup()
            return {}
        raise ValueError("Unsupported operation")

    async def hook(self, name, script, timeout_ms):
        with tempfile.TemporaryFile() as output:
            proc = await self.spawn(
                name,
                [bash_command(), "--noprofile", "--norc", "-s"],
                stdin=asyncio.subprocess.PIPE,
                stdout=output,
                stderr=output,
            )
            try:
                await asyncio.wait_for(proc.communicate(script.encode()), timeout_ms / 1000)
                if proc.returncode:
                    raise FactoryError("hook_failed", "Local hook failed")
                output.seek(0)
                return {"output": output.read(65536).decode(errors="replace")}
            except TimeoutError as exc:
                raise FactoryError(
                    "hook_timeout", f"Hook exceeded its {timeout_ms / 1000:g} s timeout"
                ) from exc
            finally:
                await self.kill(proc)

    async def snapshot(self, workspace):
        """Capture committed and uncommitted content without touching the operator's index."""
        with tempfile.TemporaryDirectory() as temp:
            env = local_environment({"GIT_INDEX_FILE": str(Path(temp) / "index")})
            head = (await self.git(workspace.path, "rev-parse", "HEAD")).decode().strip()
            await self.git(workspace.path, "read-tree", head, env=env)
            await self.git(workspace.path, "add", "--all", "--", ".", env=env)
            tree = (await self.git(workspace.path, "write-tree", env=env)).decode().strip()
            return head, tree

    async def collect(self, name, workspace, directory, *, expected_snapshot=None):
        await self.verify(workspace)
        head, tree = await self.snapshot(workspace)
        if expected_snapshot and expected_snapshot != (head, tree):
            raise FactoryError(
                "worktree_outdated", "Le worktree a changé pendant la publication. Actualisez le diff."
            )
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as temp:
            patch = await self.git(
                workspace.path,
                "diff",
                "--binary",
                "--no-ext-diff",
                "--no-textconv",
                workspace.base_sha,
                tree,
                "--",
            )
            names = await self.git(workspace.path, "diff", "--name-status", workspace.base_sha, tree, "--")
            bundle = Path(temp) / "changes.bundle"
            await self.git(workspace.path, "bundle", "create", str(bundle), "refs/heads/" + workspace.branch)
            if len(patch) > ARTIFACT_LIMIT or bundle.stat().st_size > ARTIFACT_LIMIT:
                raise FactoryError("artifacts_too_large", "Artifacts exceed 128 MiB")
            await self.verify(workspace)
            if (await self.git(workspace.path, "rev-parse", "HEAD")).decode().strip() != head:
                raise FactoryError("workspace_changed", "Le worktree a changé pendant l’export. Réessayez.")
            result = {
                "head_sha": head,
                "tree_sha": tree,
                "base_sha": workspace.base_sha,
                "branch": workspace.branch,
                "files": names.decode(errors="replace"),
                "patch_sha256": hashlib.sha256(patch).hexdigest(),
                "execution_mode": self.mode,
            }
            staging = Path(temp)
            (staging / "changes.patch").write_bytes(patch)
            (staging / "manifest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            for filename in ("changes.bundle", "changes.patch", "manifest.json"):
                (staging / filename).replace(directory / filename)
            return result

    async def cleanup(self, key):
        workspace = self.read_workspace(key)
        async with self.locks.setdefault(workspace.repository, asyncio.Lock()):
            if any(s["workspace"].key == key for s in self.names.values()):
                raise FactoryError("workspace_active", "Workspace is already running")
            await self.verify(workspace)
            # Only the managed, verified worktree is removed. Its branch remains in the repository.
            await self.git(workspace.repository, "worktree", "remove", "--force", workspace.path)
            self.metadata_path(key).unlink()

    async def discard(self, key):
        """Removes a disposable worktree (planning) and its branch: nothing of it is kept."""
        workspace = self.read_workspace(key)
        await self.cleanup(key)
        await self.git(workspace.repository, "branch", "-D", workspace.branch)

    async def reap(self):
        # Supervisors terminate their own descendants when the owning service exits.
        return {"removed": 0}
