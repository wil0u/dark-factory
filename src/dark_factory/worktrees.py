"""Open a managed local worktree on the operator's desktop."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path

from .domain import FactoryError, Workspace, now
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


def stale_diff():
    return FactoryError(
        "worktree_outdated",
        "Le diff ne correspond plus au worktree. Actualisez le diff et relisez les changements.",
    )


async def checked_snapshot(orchestrator, run):
    workspace = await validate_worktree(orchestrator, run)
    head, tree = await orchestrator.backend_for(run).snapshot(workspace)
    artifacts = run.get("artifacts") or {}
    if head != artifacts.get("head_sha") or tree != artifacts.get("tree_sha"):
        raise stale_diff()
    return workspace


def reviewable_run(store, run_id):
    run = store.get("runs", run_id)
    if not run:
        raise FactoryError("run_not_found", "Exécution introuvable.")
    item = store.get("issues", run["issue_id"])
    if (
        not item
        or item.get("run_id") != run_id
        or run["status"] not in {"awaiting_review", "completed", "failed", "interrupted"}
    ):
        raise FactoryError("not_reviewable", "Seule la dernière exécution terminée peut être actualisée.")
    return run, item


async def worktree_status(orchestrator, run_id):
    run, _ = reviewable_run(orchestrator.store, run_id)
    try:
        await checked_snapshot(orchestrator, run)
    except FactoryError as exc:
        if exc.code != "worktree_outdated":
            raise
        return {"stale": True}
    return {"stale": False}


async def refresh_artifacts(orchestrator, run_id):
    async with orchestrator.lock:
        store = orchestrator.store
        run, item = reviewable_run(store, run_id)
        workspace = await validate_worktree(orchestrator, run)
        backend = orchestrator.backend_for(run)
        previous = run.get("artifacts") or {}
        artifacts = await backend.collect(None, workspace, store.directory / "artifacts" / run_id)
        changed = any(previous.get(key) != artifacts[key] for key in ("tree_sha", "head_sha"))
        run["artifacts"] = artifacts
        if changed:
            run["worktree_refreshed_at"] = now()
            if item["status"] == "reviewed":
                item.update(status="awaiting_review", decision_fingerprint=None)
                store.put("issues", item["id"], item)
        store.put("runs", run_id, run)
        event = {"event": "worktree_refreshed", "changed": changed}
        store.add_run_event(run_id, event)
        await orchestrator.emit({"run_id": run_id, "issue_id": item["id"], **event})
        return {"changed": changed}
