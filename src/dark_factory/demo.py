from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from .domain import AgentProfile, FactoryError, Settings, Source, Workspace
from .execution import process


async def configure_demo(store):
    repo = store.directory / "demo-repository"
    repo.mkdir(parents=True, exist_ok=True)
    if not (repo / ".git").exists():
        await process(["git", "init", str(repo)])
        (repo / "README.md").write_text("# Demonstration repository\n\nNo real model or ticket provider.\n")
        await process(["git", "-C", str(repo), "add", "README.md"])
        await process(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "user.name=Dark Factory Demo",
                "-c",
                "user.email=demo@localhost",
                "commit",
                "-m",
                "Initialize isolated demonstration",
            ]
        )
    workflow = store.directory / "DEMO-WORKFLOW.md"
    workflow.write_text(
        "---\ntracker:\n  kind: demo\n  active_states: [Ready]\n"
        "  terminal_states: [Done]\npolling:\n  interval_ms: 1000\n---\n"
        "Implement {{ issue.identifier }}: {{ issue.title }}\n{{ issue.description }}\n",
        encoding="utf-8",
    )
    if not store.settings().sources:
        store.save_settings(
            Settings(sources=[Source(id="demo", workflow=str(workflow), repository=str(repo))])
        )
    return DemoBackend(store.directory, repo)


class DemoBackend:
    isolated = False  # Permission requests are never auto-approved outside a real sandbox.

    def __init__(self, directory: Path, repository: Path):
        self.directory, self.repository = directory, repository
        self.workspaces = {}
        self.names = {}

    async def doctor(self):
        return {"ready": True, "demo": True, "message": "Simulation only; sandbox was not tested"}

    async def reap(self):
        return {"removed": 0}

    async def prepare(self, key, source, sha):
        if Path(source.repository).resolve() != self.repository.resolve():
            raise FactoryError(
                "demo_repository_required", "Demo mode only accepts its generated demonstration repository"
            )
        target = self.directory / "demo-workspaces" / key
        created = not target.exists()
        if created:
            await process(["git", "clone", "--no-hardlinks", str(self.repository), str(target)])
        self.workspaces[key] = target
        return Workspace(key=key, path="/workspace", base_sha=sha, created_now=created)

    async def start(self, name, workspace, profile, env):
        if env:
            raise FactoryError("demo_no_secrets", "Do not configure secrets for the demonstration agent")
        self.names[name] = self.workspaces[workspace.key]

    def agent_command(self, name, profile: AgentProfile):
        if getattr(sys, "frozen", False):
            helper = Path(sys.executable).with_name("DarkFactoryCLI.exe")
            if not helper.is_file():
                raise FactoryError(
                    "demo_helper_missing", "DarkFactoryCLI.exe is required for the packaged demo"
                )
            return [str(helper), "--demo-agent", str(self.names[name])]
        return [sys.executable, "-m", "dark_factory.demo_agent", str(self.names[name])]

    async def hook(self, name, script, timeout_ms):
        raise FactoryError("demo_hooks_disabled", "Shell hooks are disabled in demo mode")

    def workspace_path(self, name):
        return str(self.names[name])

    async def file_or_terminal(self, name, data):
        raise FactoryError(
            "demo_tools_disabled", "Filesystem and terminal delegation are disabled in demo mode"
        )

    async def stop(self, name):
        self.names.pop(name, None)

    async def collect(self, name, workspace, directory):
        repo = self.names[name]
        await process(["git", "-C", str(repo), "add", "--all"])
        patch = await process(["git", "-C", str(repo), "diff", "--cached", "--binary", workspace.base_sha])
        filenames = await process(
            ["git", "-C", str(repo), "diff", "--cached", "--name-status", workspace.base_sha]
        )
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "changes.patch").write_bytes(patch)
        await process(
            ["git", "-C", str(repo), "bundle", "create", str(directory / "changes.bundle"), "--all"]
        )
        result = {"base_sha": workspace.base_sha, "files": filenames.decode(), "demo": True}
        (directory / "manifest.json").write_text(json.dumps(result))
        return result

    async def cleanup(self, key):
        path = (self.directory / "demo-workspaces" / key).resolve()
        root = (self.directory / "demo-workspaces").resolve()
        if not path.is_relative_to(root) or path == root:
            raise ValueError("Invalid demo workspace")
        if path.exists():
            shutil.rmtree(path)
