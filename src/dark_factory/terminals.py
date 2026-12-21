"""Open a native, interactive desktop terminal for an external session."""

from __future__ import annotations

import asyncio
import base64
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from .domain import FactoryError
from .worktrees import desktop_environment


def terminal_argv(command: str, *, platform=None, which=None) -> list[str]:
    """Resolve before opening the editor, so missing terminals do not cause a partial launch."""
    platform = platform or sys.platform
    which = which or (lambda name: shutil.which(name, path=desktop_environment().get("PATH")))
    if platform == "win32":
        executable = which("pwsh.exe") or which("powershell.exe")
        if not executable and os.environ.get("SystemRoot"):
            powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            if powershell.is_file():
                executable = str(powershell)
        if executable:
            # Encode the already quoted command, without passing it through cmd.exe.
            script = "$ErrorActionPreference = 'Stop'\n" + command
            encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
            return [executable, "-NoLogo", "-NoExit", "-EncodedCommand", encoded]
    else:
        # A failed cd must not resume in another folder. Keep a shell open after the CLI exits.
        script = "(\nset -e\n" + command + "\n)\nexec /bin/sh"
        if platform == "darwin":
            executable = which("osascript")
            if executable:
                apple_script = (
                    'on run argv\n tell application "Terminal"\n'
                    " activate\n do script (item 1 of argv)\n end tell\nend run"
                )
                return [executable, "-e", apple_script, "/bin/sh -c " + shlex.quote(script)]
        else:
            for name, flag in (
                ("x-terminal-emulator", "-e"),
                ("gnome-terminal", "--"),
                ("konsole", "-e"),
                ("xfce4-terminal", "-x"),
                ("xterm", "-e"),
            ):
                if executable := which(name):
                    return [executable, flag, "/bin/sh", "-c", script]
    raise FactoryError("terminal_unavailable", "Aucun terminal compatible disponible sur ce poste.")


async def launch(argv: list[str], directory: str) -> None:
    def spawn():
        # Popen has no asyncio transport that could kill the terminal on event-loop shutdown.
        process = subprocess.Popen(
            argv,
            cwd=directory,
            env=desktop_environment(),
            # Keep handles unset: Windows must attach them to the new visible console.
            **({"creationflags": 0x00000010} if sys.platform == "win32" else {"start_new_session": True}),
        )
        try:
            status = process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            return  # The interactive terminal remains open after Dark Factory exits.
        if status:
            raise OSError("Terminal launcher failed")

    await asyncio.to_thread(spawn)
