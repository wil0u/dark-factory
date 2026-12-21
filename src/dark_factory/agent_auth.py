"""Read-only connection checks. Never run a login or expose CLI output/credentials."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shlex

from .domain import FactoryError, now
from .secrets import Secrets

AUTH_TIMEOUT = 10


def claude_command(command):
    """Only known adapter entry points support the bundled CLI's --cli switch."""
    parts = [re.sub(r"[\\/]+", "/", arg).lower() for arg in command]
    executable = parts[0].rsplit("/", 1)[-1]
    if len(parts) == 1 and executable in {
        "claude-agent-acp",
        "claude-agent-acp.exe",
        "claude-agent-acp.cmd",
    }:
        return command
    if (
        len(parts) == 2
        and executable in {"node", "node.exe"}
        and parts[1].endswith("/@agentclientprotocol/claude-agent-acp/dist/index.js")
    ):
        return command
    return None


def terminal_command(command):
    if os.name == "nt":
        return "& " + " ".join("'" + arg.replace("'", "''") + "'" for arg in command)
    return shlex.join(command)


async def authentication(profile, *, mode="local", secrets=None):
    result = {
        "profile_id": profile.id,
        "status": "unknown",
        "message": "Connexion non vérifiée : utilisez le CLI de cet agent pour vous authentifier.",
        "checked_at": now(),
        "login_command": None,
        "shell": "PowerShell" if os.name == "nt" else "Terminal",
    }
    if mode != "local":
        result["message"] = (
            "Connexion non vérifiée : contrôlez les identifiants dans l’environnement de l’agent."
        )
        return result
    command = claude_command(profile.command)
    if command is None:
        return result
    from .local import local_environment

    try:
        vault = secrets or Secrets()
        extra = await asyncio.to_thread(
            lambda: {key: vault.resolve(ref) for key, ref in profile.secret_env.items()}
        )
        env = local_environment(extra)
    except FactoryError:
        result.update(
            status="missing_secret", message="Un secret du profil manque. Renseignez-le dans Configuration."
        )
        result["login_command"] = None
        return result
    except Exception:
        result["message"] = "Connexion non vérifiée : le coffre de secrets du profil est indisponible."
        return result
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            "--cli",
            "auth",
            "status",
            "--json",
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            **({"creationflags": 0x08000000} if os.name == "nt" else {}),
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), AUTH_TIMEOUT)
        value = json.loads(stdout)
        # A logged-out CLI exits 1 with valid JSON. Other failures prove nothing.
        if not isinstance(value, dict) or proc.returncode not in {0, 1}:
            return result
        if value.get("loggedIn") is True and proc.returncode == 0:
            result.update(
                status="authenticated",
                message="Connexion Claude disponible. Vous pouvez relancer votre tâche.",
            )
        elif value.get("loggedIn") is False:
            result.update(
                status="required",
                message="Claude n’est pas connecté. Connectez-vous dans votre terminal, puis vérifiez la connexion ici.",
            )
    except (OSError, ValueError, TimeoutError):
        result["message"] = (
            "Connexion non vérifiée : le CLI Claude est indisponible ou n’a pas répondu correctement."
        )
    finally:
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()
    if result["status"] in {"authenticated", "required"}:
        result["login_command"] = terminal_command([*command, "--cli", "auth", "login"])
    return result


async def authentication_checks(result, settings, secrets=None):
    """Enrich both desktop/API and CLI doctor with the same connection checks."""
    if result.get("execution_mode") != "local":
        return result
    used = {
        profile
        for source in settings.sources
        for profile in [source.profile, *(rule.profile or source.profile for rule in source.launch_rules)]
    }
    connections = await asyncio.gather(
        *(authentication(profile, secrets=secrets) for profile in settings.profiles)
    )
    checks = []
    for connection in connections:
        status = connection["status"]
        checks.append(
            {
                "name": connection["profile_id"] + " · connexion",
                "kind": "authentication",
                "ready": status == "authenticated",
                "optional": status == "unknown" or bool(used and connection["profile_id"] not in used),
                "message": connection["message"],
                "authentication": connection,
            }
        )
    all_checks = [*result.get("checks", []), *checks]
    return {
        **result,
        "checks": all_checks,
        "ready": result["ready"] and all(c["ready"] for c in checks if not c["optional"]),
        "authentication_verified": all(
            c["ready"] for c in checks if not used or c["authentication"]["profile_id"] in used
        ),
    }
