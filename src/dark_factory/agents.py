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
    EnvVariable,
    FileSystemCapabilities,
    Implementation,
    McpServerStdio,
    ReadTextFileResponse,
    RequestPermissionResponse,
    TerminalOutputResponse,
    TextContentBlock,
    WaitForTerminalExitResponse,
    WriteTextFileResponse,
)

from .domain import FactoryError

# Tool kinds a read-only (planning) session may still be granted: looking, searching, thinking and
# running commands in its disposable worktree. Edits, deletions, moves and leaving plan mode are refused.
READ_ONLY_KINDS = {"read", "search", "think", "fetch", "execute"}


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
    def __init__(self, backend, name, emit, *, read_only=False):
        self.backend, self.name, self.emit = backend, name, emit
        self.read_only = read_only
        self.last_activity = time.monotonic()
        self.text = ""
        self.last_update = None
        self.terminals = {}
        # The plan an agent submits when it asks to leave plan mode (Claude's ExitPlanMode).
        self.proposed_plan = ""
        self.plan_request_id = None

    async def session_update(self, session_id, update, **kwargs):
        self.last_activity = time.monotonic()
        event = update.model_dump(mode="json", by_alias=True, exclude_none=True)
        kind = event.get("sessionUpdate")
        # A new action or reply means the agent continued after the rejection.
        if kind == "agent_message_chunk" or (
            kind == "tool_call" and event.get("toolCallId") != self.plan_request_id
        ):
            self.plan_request_id = None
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
        self.plan_request_id = None
        if self.read_only and tool_call.kind not in READ_ONLY_KINDS:
            plan = tool_call.raw_input.get("plan") if isinstance(tool_call.raw_input, dict) else None
            reject = next((o for o in options if o.kind == "reject_once"), None)
            if tool_call.kind == "switch_mode" and isinstance(plan, str) and plan.strip():
                self.proposed_plan = plan.strip()
                if reject:
                    self.plan_request_id = tool_call.tool_call_id
            await self.emit(
                {
                    "event": "plan_submitted" if self.plan_request_id else "permission_refused",
                    "session_id": session_id,
                    "tool_call_id": tool_call.tool_call_id,
                    "kind": tool_call.kind,
                }
            )
            # Never grant a mode change: implementation requires a separate operator decision.
            if reject:
                return RequestPermissionResponse(outcome=AllowedOutcome(option_id=reject.option_id))
            return RequestPermissionResponse(outcome=DeniedOutcome())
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
        if self.read_only:
            await self.emit({"event": "write_refused", "session_id": session_id})
            raise RequestError.invalid_request({"reason": "This planning session is read-only"})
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


def stdio_servers(backend, name, servers) -> tuple[list[McpServerStdio], list[dict]]:
    """ACP descriptions of the profile's MCP servers, and those left out with the reason.

    `servers` pairs each declared McpServer with its environment, secrets already resolved.
    ACP asks for an absolute command: the backend resolves it where the agent runs.
    """
    kept, skipped = [], []
    for server, env in servers:
        command = (
            backend.mcp_command(name, server.command) if hasattr(backend, "mcp_command") else server.command
        )
        if not command:
            skipped.append({"name": server.name, "reason": "command_not_found"})
            continue
        kept.append(
            McpServerStdio(
                name=server.name,
                command=command,
                args=list(server.args),
                env=[EnvVariable(name=key, value=value) for key, value in env.items()],
            )
        )
    return kept, skipped


def model_option(config_options):
    """The session option that selects the model, as (id, values, current value), or None."""
    options = [o for o in config_options or [] if getattr(o, "type", None) == "select"]
    option = next((o for o in options if o.category == "model"), None) or next(
        (o for o in options if o.id == "model" and not o.category), None
    )
    if not option:
        return None
    values = []
    for item in option.options:
        # Options come either flat or in named groups.
        values.extend(getattr(item, "options", None) or [item])
    return option.id, [{"id": v.value, "name": v.name} for v in values], option.current_value


async def initialize(conn, timeout):
    initialized = await asyncio.wait_for(
        conn.initialize(
            protocol_version=1,
            client_capabilities=ClientCapabilities(
                fs=FileSystemCapabilities(read_text_file=True, write_text_file=True), terminal=True
            ),
            client_info=Implementation(name="dark-factory", version="0.1.0"),
        ),
        timeout,
    )
    if initialized.protocol_version != 1:
        raise FactoryError("protocol_incompatible", "Agent must support ACP v1")
    return initialized


class DiscoveryClient(Client):
    """Answers nothing: discovery opens a session and never prompts it."""

    async def session_update(self, session_id, update, **kwargs):
        pass

    async def request_permission(self, session_id, tool_call, options, **kwargs):
        return RequestPermissionResponse(outcome=DeniedOutcome())


async def discover_models(command, env, cwd, timeout):
    """Start the agent in `cwd`, open a session and read the models it announces.

    Returns None when the agent has no model option.
    """
    proc = await asyncio.create_subprocess_exec(
        *command,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=10 * 1024 * 1024,
        **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
    )
    conn = connect_to_agent(DiscoveryClient(), proc.stdin, proc.stdout, use_unstable_protocol=False)
    try:
        await initialize(conn, timeout)
        session = await asyncio.wait_for(conn.new_session(cwd=str(cwd), mcp_servers=[]), timeout)
        return model_option(session.config_options)
    except TimeoutError as exc:
        raise FactoryError("response_timeout", "The agent did not answer in time") from exc
    finally:
        with contextlib.suppress(Exception):
            await conn.close()
        if proc.returncode is None:
            proc.kill()
        await proc.wait()


class AskClient(DiscoveryClient):
    """Keeps the agent's reply to a single question; refuses every tool, like discovery."""

    def __init__(self):
        self.text = ""

    async def session_update(self, session_id, update, **kwargs):
        event = update.model_dump(mode="json", by_alias=True, exclude_none=True)
        if event.get("sessionUpdate") == "agent_message_chunk":
            self.text = (self.text + event.get("content", {}).get("text", ""))[-200000:]


async def ask_agent(command, env, cwd, prompt, timeout):
    """One question to the agent in an empty directory, without tools: its text answer.

    For setup help (such as suggesting the columns of a spreadsheet), never for code work.
    """
    proc = await asyncio.create_subprocess_exec(
        *command,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=10 * 1024 * 1024,
        **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
    )
    client = AskClient()
    conn = connect_to_agent(client, proc.stdin, proc.stdout, use_unstable_protocol=False)
    try:
        await initialize(conn, 30)
        session = await asyncio.wait_for(conn.new_session(cwd=str(cwd), mcp_servers=[]), 30)
        result = await asyncio.wait_for(
            conn.prompt(session_id=session.session_id, prompt=[TextContentBlock(text=prompt)]), timeout
        )
        if result.stop_reason != "end_turn" and not client.text:
            raise FactoryError("turn_" + result.stop_reason, "Agent stopped: " + result.stop_reason)
        return client.text
    except TimeoutError as exc:
        raise FactoryError("response_timeout", "The agent did not answer in time") from exc
    finally:
        with contextlib.suppress(Exception):
            await conn.close()
        if proc.returncode is None:
            proc.kill()
        await proc.wait()


class ACPSession:
    def __init__(self, backend, name, profile, config, emit, mcp_servers=(), *, read_only=False, model=None):
        self.backend, self.profile = backend, profile.with_model(model)
        self.name, self.config, self.emit = name, config, emit
        self.read_only = read_only
        # (McpServer, resolved env) pairs: secrets are never stored on the profile.
        self.mcp_servers = list(mcp_servers)
        # A model passed as an argument is already in the command; otherwise it is an ACP option.
        self.model = model if model and not profile.model_arg else None
        self.requested = model
        self.announced, self.discovered = None, False
        self.proc = self.conn = None
        self.session_id = None
        self.client = ACPClient(backend, name, emit, read_only=read_only)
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
            initialized = await initialize(self.conn, self.config.read_timeout_ms / 1000)
            capabilities = initialized.agent_capabilities
            agent_metadata = {
                "agent_info": initialized.agent_info.model_dump(mode="json", by_alias=True, exclude_none=True)
                if initialized.agent_info
                else {},
                "resume_capabilities": {
                    "load": bool(capabilities.load_session),
                    "list": capabilities.session_capabilities is not None
                    and capabilities.session_capabilities.list is not None,
                },
            }
            cwd = (
                self.backend.workspace_path(self.name)
                if hasattr(self.backend, "workspace_path")
                else "/workspace"
            )
            servers, skipped = stdio_servers(self.backend, self.name, self.mcp_servers)
            if servers and not self.profile.forwards_mcp:
                # Sent anyway (harmless), but the operator must know the agent will not use them.
                skipped += [{"name": s.name, "reason": "agent_ignores_mcp"} for s in servers]
            options = {}
            root = getattr(self.backend, "skill_root", lambda _: None)(self.name)
            if root:
                if getattr(capabilities.session_capabilities, "additional_directories", None) is None:
                    raise FactoryError(
                        "skills_unsupported",
                        "ACP sessionCapabilities.additionalDirectories missing. Upgrade your adapter or remove skills.",
                    )
                options["additional_directories"] = [root]
                await self.emit(
                    {
                        "event": "skills_requested",
                        "message": "ACP directory access requested. Check skill discovery in the agent response.",
                    }
                )
            session = await asyncio.wait_for(
                self.conn.new_session(cwd=cwd, mcp_servers=servers, **options),
                self.config.read_timeout_ms / 1000,
            )
            self.session_id = session.session_id
            await self.emit(
                {
                    "event": "session_started",
                    "session_id": self.session_id,
                    **agent_metadata,
                    **({"mcp_servers": [s.name for s in servers]} if servers else {}),
                }
            )
            if skipped:
                await self.emit(
                    {"event": "mcp_servers_skipped", "session_id": self.session_id, "servers": skipped}
                )
            self.announced, self.discovered = model_option(session.config_options), True
            if self.model:
                await self.select_model()
            elif self.requested:
                await self.emit(
                    {"event": "model_selected", "session_id": self.session_id, "model": self.requested}
                )
            if self.read_only:
                await self.enter_plan_mode(session.modes)
        except FileNotFoundError as exc:
            raise FactoryError("agent_not_found", "Agent executable is missing") from exc
        except TimeoutError as exc:
            raise FactoryError("response_timeout", "ACP startup timed out", retryable=True) from exc

    @property
    def proposed_plan(self):
        return self.client.proposed_plan

    async def enter_plan_mode(self, modes):
        """Switches to the agent's own plan mode when it offers one; the client refuses writes anyway."""
        mode = next(
            (m for m in (modes.available_modes if modes else []) if "plan" in (m.id + " " + m.name).lower()),
            None,
        )
        if not mode:
            await self.emit({"event": "plan_mode_unavailable", "session_id": self.session_id})
            return
        if modes.current_mode_id != mode.id:
            try:
                await asyncio.wait_for(
                    self.conn.set_session_mode(session_id=self.session_id, mode_id=mode.id),
                    self.config.read_timeout_ms / 1000,
                )
            except Exception:
                await self.emit({"event": "plan_mode_unavailable", "session_id": self.session_id})
                return
        await self.emit({"event": "plan_mode", "session_id": self.session_id, "mode": mode.id})

    async def select_model(self):
        if not self.announced:
            raise FactoryError(
                "model_unsupported",
                "The agent cannot change models over ACP: declare model_arg in its profile",
            )
        option_id, values, current = self.announced
        if values and self.model not in {v["id"] for v in values}:
            raise FactoryError("model_unsupported", f"The agent does not offer the model {self.model}")
        if current != self.model:
            await asyncio.wait_for(
                self.conn.set_config_option(
                    config_id=option_id, session_id=self.session_id, value=self.model
                ),
                self.config.read_timeout_ms / 1000,
            )
        await self.emit({"event": "model_selected", "session_id": self.session_id, "model": self.model})

    async def drain_stderr(self):
        # Drain to prevent deadlock. Harness diagnostics may contain secrets; don't persist raw stderr.
        while await self.proc.stderr.read(65536):
            pass

    async def turn(self, prompt):
        started = self.client.last_activity = time.monotonic()
        self.client.proposed_plan = ""
        self.client.plan_request_id = None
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
            # Claude ACP maps "No, keep planning" to a cancelled turn after sending
            # the full draft. Operator cancellation raises CancelledError separately.
            submitted = self.read_only and self.client.plan_request_id is not None
            if result.stop_reason != "end_turn" and not (submitted and result.stop_reason == "cancelled"):
                raise FactoryError(
                    "turn_" + result.stop_reason,
                    "Agent stopped: " + result.stop_reason,
                    retryable=result.stop_reason in {"max_tokens", "max_turn_requests"},
                )
            usage = result.usage.model_dump(mode="json") if result.usage else None
            await self.emit({"event": "turn_completed", "session_id": self.session_id, "usage": usage})
            return self.proposed_plan if submitted else self.client.text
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
