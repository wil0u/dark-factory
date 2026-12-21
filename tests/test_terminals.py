import base64
import os
import shlex
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from dark_factory import sessions, terminals
from dark_factory.domain import AgentProfile, FactoryError


def test_windows_encodes_the_quoted_resume_command_without_cmd_interpolation():
    command = sessions.claude_command(
        AgentProfile(command=["claude-agent-acp"]),
        "historical-id",
        "C:\\work's [équipe] & $project",
        platform="win32",
        which=lambda _: "C:\\Program Files\\Claude\\agent.cmd",
    )
    argv = terminals.terminal_argv(command, platform="win32", which=lambda _: "C:/PowerShell/pwsh.exe")
    assert argv[:-1] == ["C:/PowerShell/pwsh.exe", "-NoLogo", "-NoExit", "-EncodedCommand"]
    assert base64.b64decode(argv[-1]).decode("utf-16-le") == "$ErrorActionPreference = 'Stop'\n" + command


@pytest.mark.parametrize(
    "name,flag", [("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"), ("xterm", "-e")]
)
def test_linux_terminals_receive_one_shell_script_and_keep_a_shell_after_exit(name, flag):
    command = "cd -- '/work trees/a & b'\n'/bin/claude' --resume exact-id"
    argv = terminals.terminal_argv(
        command, platform="linux", which=lambda candidate: "/bin/" + name if candidate == name else None
    )
    assert argv == ["/bin/" + name, flag, "/bin/sh", "-c", "(\nset -e\n" + command + "\n)\nexec /bin/sh"]


def test_macos_passes_the_command_as_data_to_a_static_applescript():
    command = "cd -- '/work trees/équipe'\nclaude --resume exact-id"
    argv = terminals.terminal_argv(command, platform="darwin", which=lambda _: "/usr/bin/osascript")
    assert argv[:2] == ["/usr/bin/osascript", "-e"]
    assert "do script (item 1 of argv)" in argv[2] and "exact-id" not in argv[2]
    assert shlex.split(argv[3]) == ["/bin/sh", "-c", "(\nset -e\n" + command + "\n)\nexec /bin/sh"]


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
def test_missing_terminal_is_reported_before_any_launch(platform, monkeypatch):
    monkeypatch.delenv("SystemRoot", raising=False)
    with pytest.raises(FactoryError, match="Aucun terminal compatible"):
        terminals.terminal_argv("command", platform=platform, which=lambda _: None)


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
async def test_terminal_uses_a_visible_console_the_exact_cwd_and_a_filtered_environment(
    platform, monkeypatch
):
    monkeypatch.setattr(terminals, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setenv("PROFILE_PRIVATE_TOKEN", "must-not-be-inherited")
    monkeypatch.setenv("ELECTRON_RUN_AS_NODE", "1")
    monkeypatch.setenv("DISPLAY", ":10")
    start = Mock()
    start.return_value.wait.return_value = 0
    monkeypatch.setattr(subprocess, "Popen", start)
    await terminals.launch(["terminal", "encoded script"], "/work trees/équipe & test")
    assert start.call_args.args == (["terminal", "encoded script"],)
    options = start.call_args.kwargs
    assert options["cwd"] == "/work trees/équipe & test" and not options.get("shell")
    assert "stdin" not in options and "stdout" not in options and "stderr" not in options
    assert "PROFILE_PRIVATE_TOKEN" not in options["env"] and "ELECTRON_RUN_AS_NODE" not in options["env"]
    assert options["env"]["DISPLAY"] == ":10"
    if platform == "win32":
        assert options["creationflags"] == 0x00000010 and "start_new_session" not in options
    else:
        assert options["start_new_session"] is True and "creationflags" not in options
    start.return_value.wait.return_value = 1
    with pytest.raises(OSError):
        await terminals.launch(["terminal"], "/folder")


async def test_a_long_lived_terminal_does_not_block_the_api(monkeypatch):
    process = Mock()
    process.wait.side_effect = subprocess.TimeoutExpired("terminal", 0.5)
    monkeypatch.setattr(subprocess, "Popen", Mock(return_value=process))
    await terminals.launch(["terminal"], "/folder")
    process.wait.assert_called_once_with(timeout=0.5)
    process.kill.assert_not_called()


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell and npm command wrappers")
def test_real_powershell_resumes_in_a_directory_with_spaces_and_shell_metacharacters(tmp_path):
    directory = tmp_path / "équipe's [folder] & $project"
    directory.mkdir()
    adapter = directory / "agent.cmd"
    adapter.write_text('@echo off\necho "%CD%"\necho %1 %2 %3\n', encoding="utf-8")
    command = sessions.claude_command(
        AgentProfile(command=["claude-agent-acp"]), "exact-id", str(directory), which=lambda _: str(adapter)
    )
    argv = terminals.terminal_argv(command)
    argv.remove("-NoExit")
    result = subprocess.run(argv, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert b"--cli --resume exact-id" in result.stdout
    assert b"[folder] & $project" in result.stdout
