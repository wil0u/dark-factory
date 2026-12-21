"""Open a managed local worktree on the operator's desktop."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path

from .domain import FactoryError, Workspace
from .local import local_environment


def launchers() -> dict[str, str]:
    """Only native programs chosen by the host. Never run a Windows command script."""
    if sys.platform == "win32":
        programs = [
            Path(os.environ[key]) for key in ("ProgramFiles", "ProgramFiles(x86)") if key in os.environ
        ]
        if "LOCALAPPDATA" in os.environ:
            programs.insert(0, Path(os.environ["LOCALAPPDATA"]) / "Programs")
        # The VS Code PATH entry normally contains code.cmd, one level below Code.exe.
        candidates = {
            "folder": [Path(os.environ["SystemRoot"]) / "explorer.exe"],
            "vscode": [root / "Microsoft VS Code/Code.exe" for root in programs],
            "zed": [root / "Zed/Zed.exe" for root in programs],
        }
        for directory in os.get_exec_path():
            path = Path(directory)
            if path.is_absolute():
                candidates["vscode"].append(path / "Code.exe")
                if path.name.lower() == "bin" and (path / "code.cmd").is_file():
                    candidates["vscode"].append(path.parent / "Code.exe")
                candidates["zed"].append(path / "zed.exe")
        available = {}
        for name, paths in candidates.items():
            for path in paths:
                if path.is_file():
                    available[name] = str(path)
                    break
        return available

    commands = {
        "folder": shutil.which("open" if sys.platform == "darwin" else "xdg-open"),
        "vscode": shutil.which("code"),
        "zed": shutil.which("zed") or shutil.which("zeditor"),
    }
    return {name: path for name, path in commands.items() if path}


def has_worktree(run: dict) -> bool:
    return bool(
        run.get("execution_mode") == "local" and run.get("workspace") and not run.get("workspace_removed")
    )


def desktop_environment() -> dict[str, str]:
    # Do not inherit agent secrets or ELECTRON_RUN_AS_NODE from an IDE terminal.
    desktop = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
    return local_environment({k: os.environ[k] for k in desktop if k in os.environ})


async def launch(executable: str, path: str, *, new_window: bool = False) -> None:
    process = await asyncio.create_subprocess_exec(
        executable,
        *(["--new-window"] if new_window else []),
        path,
        env=desktop_environment(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        status = await asyncio.wait_for(process.wait(), 0.5)
    except TimeoutError:
        return  # The editor itself may stay open indefinitely.
    if status:
        raise OSError("Desktop launcher failed")


async def open_worktree(orchestrator, run_id: str, target: str) -> None:
    # Serialize with cleanup. Resolve the saved key, never a path from the request.
    async with orchestrator.lock:
        run = orchestrator.store.get("runs", run_id)
        if not run:
            raise FactoryError("run_not_found", "Exécution introuvable.")
        if not has_worktree(run):
            raise FactoryError(
                "workspace_unavailable", "Aucun worktree local disponible pour cette exécution."
            )
        workspace = await validate_worktree(orchestrator, run)

        executable = (await asyncio.to_thread(launchers)).get(target)
        if not executable:
            raise FactoryError("launcher_unavailable", "Application indisponible sur ce poste.")
        try:
            await launch(executable, workspace.path)
        except OSError as exc:
            raise FactoryError("open_failed", "Impossible d’ouvrir le worktree sur ce poste.") from exc


async def validate_worktree(orchestrator, run):
    if not has_worktree(run):
        raise FactoryError("workspace_unavailable", "Aucun worktree local disponible pour cette exécution.")
    backend = orchestrator.backend_for(run)
    try:
        workspace = backend.read_workspace(run["workspace_key"])
        saved = Workspace.model_validate(run["workspace"])
        if workspace.model_copy(update={"created_now": saved.created_now}) != saved:
            raise ValueError("Workspace no longer matches the run")
        await backend.verify(workspace)
        return workspace
    except (FactoryError, OSError, ValueError, KeyError) as exc:
        raise FactoryError(
            "invalid_workspace", "Worktree introuvable ou modifié depuis l’exécution."
        ) from exc
