"""Prepare external resumption without creating a run, session or agent turn."""

from __future__ import annotations

import asyncio
import contextlib
import re
import shlex
import shutil
import sys
import uuid
from pathlib import Path

from acp import connect_to_agent

from . import terminals, worktrees
from .agent_auth import claude_command as claude_adapter
from .agents import DiscoveryClient, initialize
from .domain import FactoryError
from .local import local_environment
from .orchestrator import approval_profile_hash, safe_error


def command_name(command):
    return re.split(r"[\\/]", command[0])[-1].lower().removesuffix(".exe").removesuffix(".cmd")


def claude_entrypoint(command):
    """Keep only the known CLI entry point, including an adapter launched through Node."""
    if command_name(command) in {"claude-agent-acp", "claude"}:
        return command[:1]
    return claude_adapter(command[:2])


def compatible_profile(engine, run):
    if run.get("profile_id"):
        profile = engine.profile_by_id(run["profile_id"])
        if run.get("agent_command") != profile.command:
            raise FactoryError("session_profile_changed", "La commande du profil ACP a changé.")
        return profile
    # Legacy runs: prove compatibility from the recorded approval, never guess from the source's name.
    candidates = [
        p
        for p in engine.settings.profiles
        if approval_profile_hash(p, run.get("model")) == run.get("profile_hash")
    ]
    if len(candidates) != 1:
        # A changed profile hash cannot prove compatibility. Its source may still supply a
        # candidate, but prepare MUST then prove the exact ID and cwd through session/list.
        source = next(
            (s for s in getattr(engine.settings, "sources", []) if s.id == run.get("source_id")), None
        )
        candidate = next((p for p in engine.settings.profiles if source and p.id == source.profile), None)
        if candidate:
            return candidate
        raise FactoryError(
            "session_profile_unknown", "Impossible d’établir le profil de cette ancienne session."
        )
    return candidates[0]


def summary(engine, run):
    value = {
        "run_id": run["id"],
        "session_id": run.get("session_id"),
        "date": run.get("started_at") or run.get("approved_at"),
        "status": run["status"],
        "profile_id": run.get("profile_id"),
        "agent": run.get("agent_info"),
        "capabilities": run.get("resume_capabilities"),
        "targets": ["acp_id"],
        "unavailable": None,
    }
    try:
        profile = compatible_profile(engine, run)
        value["profile_id"] = profile.id
        if run["status"] in {"running", "queued", "retrying"}:
            raise FactoryError("session_active", "Cette session est encore active.")
        if not worktrees.has_worktree(run):
            raise FactoryError(
                "workspace_unavailable", "Worktree local supprimé ou environnement incompatible."
            )
        if not Path(run["workspace"]["path"]).is_dir():
            raise FactoryError("workspace_unavailable", "Le worktree local a été supprimé.")
        caps = run.get("resume_capabilities")
        if caps is None or (caps.get("list") and caps.get("load")):
            value["targets"].append("zed")
        if claude_entrypoint(profile.command):
            value["targets"].extend(["zed_terminal", "claude_code"])
        if len(value["targets"]) == 1:
            value["unavailable"] = "Cet agent n’annonce pas la recherche de sessions ACP (session/list)."
    except FactoryError as exc:
        value["unavailable"] = exc.message
    return value


def list_sessions(engine, issue_id):
    if not engine.store.get("issues", issue_id):
        raise FactoryError("issue_not_found", "Ticket introuvable.")
    runs = engine.store.find("runs", "issue_id", [issue_id])
    return [
        summary(engine, run)
        for run in sorted(runs, key=lambda r: r.get("started_at") or r.get("approved_at") or "", reverse=True)
        if run.get("session_id")
    ]


async def find_session(engine, run, profile, workspace):
    """Use a short-lived, permission-denying client. Never call session/new or session/load."""
    backend = engine.backend_for(run)
    name = "df-session-" + uuid.uuid4().hex
    conn = None
    await backend.start(
        name,
        workspace,
        profile,
        {key: engine.secrets.resolve(ref) for key, ref in profile.secret_env.items()},
    )
    try:
        proc = await backend.spawn_agent(name, profile)

        async def drain():
            while await proc.stderr.read(65536):
                pass

        stderr = asyncio.create_task(drain())
        try:
            conn = connect_to_agent(DiscoveryClient(), proc.stdin, proc.stdout, use_unstable_protocol=False)
            initialized = await initialize(conn, 15)
            caps = initialized.agent_capabilities
            if (
                not caps.load_session
                or not caps.session_capabilities
                or caps.session_capabilities.list is None
            ):
                raise FactoryError(
                    "session_list_unsupported", "Cet agent ne permet pas l’import des sessions ACP."
                )
            cursor, seen = None, set()
            for _ in range(100):
                result = await conn.list_sessions(cwd=workspace.path, cursor=cursor)
                found = next((s for s in result.sessions if s.session_id == run["session_id"]), None)
                if found:
                    if Path(found.cwd).resolve() != Path(workspace.path).resolve():
                        raise FactoryError(
                            "session_workspace_mismatch", "La session appartient à un autre dossier."
                        )
                    return {
                        "session_id": found.session_id,
                        "title": found.title,
                        "date": found.updated_at,
                        "agent": initialized.agent_info.model_dump(mode="json", by_alias=True)
                        if initialized.agent_info
                        else None,
                    }
                cursor = result.next_cursor
                if not cursor or cursor in seen:
                    break
                seen.add(cursor)
            raise FactoryError("session_not_found", "Session ACP introuvable dans l’historique de cet agent.")
        finally:
            if conn:
                with contextlib.suppress(Exception):
                    await conn.close()
            stderr.cancel()
            await asyncio.gather(stderr, return_exceptions=True)
    finally:
        await backend.stop(name)


def claude_command(profile, session_id, directory, *, platform=None, which=None):
    # npm's Windows entry point is a .cmd wrapper. PowerShell quoting alone cannot
    # make arbitrary shell metacharacters safe across that second parser.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,4095}", session_id):
        raise FactoryError("session_id_incompatible", "Identifiant incompatible avec la reprise Claude Code.")
    platform = platform or sys.platform
    which = which or (lambda cmd: shutil.which(cmd, path=local_environment().get("PATH")))
    name = command_name(profile.command)
    entrypoint = claude_entrypoint(profile.command)
    if not entrypoint:
        raise FactoryError(
            "session_not_claude", "Cette session n’appartient pas à un profil Claude compatible."
        )
    adapter = which(entrypoint[0]) if name != "claude" else None
    if len(entrypoint) > 1 and not Path(entrypoint[1]).is_file():
        adapter = None
    executable = adapter or which(entrypoint[0] if name == "claude" else "claude")
    if not executable:
        raise FactoryError("claude_cli_unavailable", "Claude ACP CLI ou Claude Code est absent de ce poste.")
    args = [executable, *([*entrypoint[1:], "--cli"] if adapter else []), "--resume", session_id]
    # Only the executable, cwd and exact session ID are copied. No profile arguments or environment.
    if platform == "win32":

        def quote(value):
            return "'" + value.replace("'", "''") + "'"

        return "Set-Location -LiteralPath " + quote(directory) + "\n& " + " ".join(quote(arg) for arg in args)
    return "cd -- " + shlex.quote(directory) + "\n" + " ".join(shlex.quote(arg) for arg in args)


async def prepare(engine, run_id, target):
    async with engine.lock:
        run = engine.store.get("runs", run_id)
        if not run:
            raise FactoryError("run_not_found", "Exécution introuvable.")
        session_id = run.get("session_id")
        if not session_id or len(session_id) > 4096 or any(ord(c) < 32 for c in session_id):
            raise FactoryError("session_unavailable", "Identifiant ACP indisponible ou invalide.")
        if target == "acp_id":
            return {"session_id": session_id}
        if any(
            r["workspace_key"] == run["workspace_key"]
            for r in engine.store.find("runs", "status", {"running", "queued", "retrying"})
        ):
            raise FactoryError("session_active", "Une exécution utilise encore ce worktree.")
        workspace = await worktrees.validate_worktree(engine, run)
        profile = compatible_profile(engine, run)
        command = None
        terminal_args = None
        if target in {"claude_code", "zed_terminal"}:
            command = claude_command(profile, session_id, workspace.path)
        if target == "zed_terminal":
            terminal_args = await asyncio.to_thread(terminals.terminal_argv, command)
        executable = None
        if target in {"zed", "zed_terminal"}:
            executable = (await asyncio.to_thread(worktrees.launchers)).get("zed")
            if not executable:
                raise FactoryError("launcher_unavailable", "Zed est indisponible sur ce poste.")
        found = {}
        legacy_unverified = not run.get("profile_id") and approval_profile_hash(
            profile, run.get("model")
        ) != run.get("profile_hash")
        if target == "zed" or legacy_unverified or (run.get("resume_capabilities") or {}).get("list"):
            try:
                found = await asyncio.wait_for(find_session(engine, run, profile, workspace), 30)
            except TimeoutError as exc:
                raise FactoryError(
                    "session_lookup_timeout", "L’agent n’a pas répondu à la recherche de session."
                ) from exc
            except FactoryError:
                raise
            except Exception as exc:
                error = safe_error(exc)
                raise FactoryError(
                    "session_lookup_failed", "Recherche de session indisponible : " + error["message"]
                ) from exc
        if target == "claude_code":
            return {
                **found,
                "session_id": session_id,
                "command": command,
            }
        # Keep the lock through both launches: cleanup or an internal resume must not interleave.
        try:
            await worktrees.launch(executable, workspace.path)
        except OSError as exc:
            raise FactoryError("open_failed", "Impossible d’ouvrir le worktree dans Zed.") from exc
        if terminal_args:
            try:
                await terminals.launch(terminal_args, workspace.path)
            except OSError as exc:
                raise FactoryError(
                    "terminal_open_failed", "Zed est ouvert, mais le terminal de reprise n’a pas pu démarrer."
                ) from exc
            instructions = "Zed et terminal de reprise ouverts. La CLI reprend la session sélectionnée."
        else:
            instructions = (
                "Dans Zed : Thread History → Import Threads. Choisissez cet agent, puis cette "
                "session par son identifiant. La sélection du fil reste manuelle."
            )
        return {**found, "session_id": session_id, "instructions": instructions}
