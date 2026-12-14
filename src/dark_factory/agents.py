from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import subprocess
import time
import warnings

from acp import Client, RequestError, connect_to_agent
from acp.schema import (
    AllowedOutcome,
    ClientCapabilities,
    CreateTerminalResponse,
    DeniedOutcome,
    FileSystemCapabilities,
    Implementation,
    ReadTextFileResponse,
    RequestPermissionResponse,
    TerminalOutputResponse,
    TextContentBlock,
    WaitForTerminalExitResponse,
    WriteTextFileResponse,
)

from .domain import FactoryError


class IgnoreUnknownNotifications(logging.Filter):
    """Drop the SDK's traceback when an agent sends a notification this client does not handle.

    claude-agent-acp sends notifications outside stable ACP (auth/status_update,
    quota/status_update). A notification expects no answer, so rejecting it changes nothing for
    the run; the SDK still logs a full traceback for each one. Other ACP errors are kept.
    """

    def filter(self, record):
        exc = record.exc_info[1] if record.exc_info else None
        return not (
            str(record.msg).startswith("Unhandled error while handling notification")
            and isinstance(exc, RequestError)
            and exc.code == -32601  # Method not found
        )


logging.getLogger("acp.connection").addFilter(IgnoreUnknownNotifications())
# The SDK also warns once per unstable method before rejecting it; this client stays on stable ACP.
warnings.filterwarnings(
    "ignore", message=r"The method \S+ is part of the unstable protocol", category=UserWarning
)


class ACPClient(Client):
    def __init__(self, backend, name, emit):
        self.backend, self.name, self.emit = backend, name, emit
        self.last_activity = time.monotonic()
        self.text = ""
        self.last_update = None
        self.terminals = {}

    async def session_update(self, session_id, update, **kwargs):
        self.last_activity = time.monotonic()
        event = update.model_dump(mode="json", by_alias=True, exclude_none=True)
        kind = event.get("sessionUpdate")
        # Do not persist private reasoning streams.
        if kind == "agent_thought_chunk":
            return
        previous, self.last_update = self.last_update, kind
        if kind == "agent_message_chunk":
            chunk = event.get("content", {}).get("text", "")
            # A message that follows a tool call is a new paragraph, not the end of the previous one.
            if chunk and self.text and previous != "agent_message_chunk":
                chunk = "\n\n" + chunk
            self.text = (self.text + chunk)[-1000000:]
            # The text arrives a few words at a time and is kept whole as the final message:
            # recording each piece would bury the actions in the activity log and refresh the UI per word.
            return
        if kind == "tool_call_update" and not ({"title", "status"} & event.keys()):
            # Progress without a new title or status (streamed output) adds nothing to the log.
            return
        await self.emit({"event": "agent_update", "session_id": session_id, "data": event})

    async def request_permission(self, session_id, tool_call, options, **kwargs):
        self.last_activity = time.monotonic()
        option = next((o for o in options if o.kind == "allow_once"), None)
        if (self.backend.isolated or getattr(self.backend, "allow_permissions", False)) and option:
            await self.emit(
                {
                    "event": "permission_allowed",
                    "session_id": session_id,
                    "tool_call_id": tool_call.tool_call_id,
                }
            )
            return RequestPermissionResponse(outcome=AllowedOutcome(option_id=option.option_id))
        return RequestPermissionResponse(outcome=DeniedOutcome())

    async def read_text_file(self, session_id, path, line=None, limit=None, **kwargs):
        result = await self.backend.file_or_terminal(
            self.name, {"op": "read", "path": path, "line": line, "limit": limit}
        )
        return ReadTextFileResponse(**result)

    async def write_text_file(self, session_id, path, content, **kwargs):
        await self.backend.file_or_terminal(self.name, {"op": "write", "path": path, "content": content})
        return WriteTextFileResponse()

    async def create_terminal(
        self, session_id, command, args=None, env=None, cwd=None, output_byte_limit=None, **kwargs
    ):
        result = await self.backend.file_or_terminal(
            self.name,
            {
                "op": "terminal_create",
                "command": command,
                "args": args,
                "cwd": cwd,
                "env": [x.model_dump() for x in env or []],
            },
        )
        self.terminals[result["terminal_id"]] = min(output_byte_limit or 1048576, 10485760)
        return CreateTerminalResponse(**result)

    async def terminal_output(self, session_id, terminal_id, **kwargs):
        if terminal_id not in self.terminals:
            raise ValueError("Unknown terminal")
        result = await self.backend.file_or_terminal(
            self.name,
            {
                "op": "terminal_output",
                "terminal_id": terminal_id,
                "output_byte_limit": self.terminals[terminal_id],
            },
        )
        return TerminalOutputResponse(**result)

    async def wait_for_terminal_exit(self, session_id, terminal_id, **kwargs):
        while True:
            result = await self.terminal_output(session_id, terminal_id)
            if result.exit_status:
                return WaitForTerminalExitResponse(**result.exit_status.model_dump())
            await asyncio.sleep(0.25)

    async def kill_terminal(self, session_id, terminal_id, **kwargs):
        if terminal_id not in self.terminals:
            raise ValueError("Unknown terminal")
        await self.backend.file_or_terminal(self.name, {"op": "terminal_kill", "terminal_id": terminal_id})
        return {}

    async def release_terminal(self, session_id, terminal_id, **kwargs):
        if terminal_id in self.terminals:
            await self.backend.file_or_terminal(
                self.name, {"op": "terminal_release", "terminal_id": terminal_id}
            )
            self.terminals.pop(terminal_id)
        return {}

    async def ext_method(self, method, params):
        raise FactoryError("unsupported_method", "ACP extension is not supported")

    async def ext_notification(self, method, params):
        pass


class ACPSession:
    def __init__(self, backend, name, profile, config, emit):
        self.backend, self.name, self.profile = backend, name, profile
        self.config, self.emit = config, emit
        self.proc = self.conn = None
        self.session_id = None
        self.client = ACPClient(backend, name, emit)
        self.stderr_task = None

    async def start(self):
        # The host child gets a minimal environment, never tracker credentials.
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "TEMP",
                "TMP",
                "COMSPEC",
                "PATHEXT",
                "LANG",
                "XDG_RUNTIME_DIR",
            }
        }
        try:
            if hasattr(self.backend, "spawn_agent"):
                self.proc = await self.backend.spawn_agent(self.name, self.profile)
            else:
                command = self.backend.agent_command(self.name, self.profile)
                self.proc = await asyncio.create_subprocess_exec(
                    *command,
                    env=env,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    limit=10 * 1024 * 1024,
                    **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
                )
            self.stderr_task = asyncio.create_task(self.drain_stderr())
            self.conn = connect_to_agent(
                self.client, self.proc.stdin, self.proc.stdout, use_unstable_protocol=False
            )
            initialized = await asyncio.wait_for(
                self.conn.initialize(
                    protocol_version=1,
                    client_capabilities=ClientCapabilities(
                        fs=FileSystemCapabilities(read_text_file=True, write_text_file=True), terminal=True
                    ),
                    client_info=Implementation(name="dark-factory", version="0.1.0"),
                ),
                self.config.read_timeout_ms / 1000,
            )
            if initialized.protocol_version != 1:
                raise FactoryError("protocol_incompatible", "Agent must support ACP v1")
            cwd = (
                self.backend.workspace_path(self.name)
                if hasattr(self.backend, "workspace_path")
                else "/workspace"
            )
            session = await asyncio.wait_for(
                self.conn.new_session(cwd=cwd, mcp_servers=[]), self.config.read_timeout_ms / 1000
            )
            self.session_id = session.session_id
            await self.emit({"event": "session_started", "session_id": self.session_id})
        except FileNotFoundError as exc:
            raise FactoryError("agent_not_found", "Agent executable is missing") from exc
        except TimeoutError as exc:
            raise FactoryError("response_timeout", "ACP startup timed out", retryable=True) from exc

    async def drain_stderr(self):
        # Drain to prevent deadlock. Harness diagnostics may contain secrets; don't persist raw stderr.
        while await self.proc.stderr.read(65536):
            pass

    async def turn(self, prompt):
        started = self.client.last_activity = time.monotonic()
        pending = asyncio.create_task(
            self.conn.prompt(session_id=self.session_id, prompt=[TextContentBlock(text=prompt)])
        )
        try:
            while not pending.done():
                await asyncio.wait({pending}, timeout=0.25)
                if pending.done():
                    break
                current = time.monotonic()
                # stall_timeout_ms bounds silence; turn_timeout_ms bounds the whole turn, even when
                # the agent keeps reporting activity.
                silence = current - self.client.last_activity
                if self.config.stall_timeout_ms > 0 and silence * 1000 > self.config.stall_timeout_ms:
                    raise FactoryError("agent_stalled", "Agent stopped reporting activity", retryable=True)
                if (current - started) * 1000 > self.config.turn_timeout_ms:
                    raise FactoryError("turn_timeout", "Agent turn timed out", retryable=True)
                if self.proc.returncode is not None and not pending.done():
                    raise FactoryError(
                        "agent_exit", "Agent process exited before completing its turn", retryable=True
                    )
            result = await pending
            if result.stop_reason != "end_turn":
                raise FactoryError(
                    "turn_" + result.stop_reason,
                    "Agent stopped: " + result.stop_reason,
                    retryable=result.stop_reason in {"max_tokens", "max_turn_requests"},
                )
            usage = result.usage.model_dump(mode="json") if result.usage else None
            await self.emit({"event": "turn_completed", "session_id": self.session_id, "usage": usage})
            return self.client.text
        finally:
            if not pending.done():
                pending.cancel()
                with contextlib.suppress(BaseException):
                    await pending

    async def close(self):
        if self.conn:
            if self.session_id:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(self.conn.cancel(session_id=self.session_id), 2)
            with contextlib.suppress(Exception):
                await self.conn.close()
        if self.proc:
            if hasattr(self.backend, "kill"):
                await self.backend.kill(self.proc)
            elif self.proc.returncode is None:
                self.proc.kill()
                await self.proc.wait()
        if self.stderr_task:
            self.stderr_task.cancel()
            with contextlib.suppress(BaseException):
                await self.stderr_task
