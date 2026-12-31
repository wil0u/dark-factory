"""Deterministic real ACP fixture for native and frozen backend tests."""

import asyncio
import os
import sys
from pathlib import Path

from acp import Agent, InitializeResponse, NewSessionResponse, PromptResponse, run_agent
from acp.schema import AgentMessageChunk, PermissionOption, TextContentBlock, ToolCallProgress


class LocalAgent(Agent):
    def on_connect(self, conn):
        self.conn = conn

    async def initialize(self, protocol_version, **kwargs):
        if "--skills" in sys.argv:
            return InitializeResponse(
                protocol_version=1, agent_capabilities={"sessionCapabilities": {"additionalDirectories": {}}}
            )
        return InitializeResponse(protocol_version=1)

    async def new_session(self, cwd, **kwargs):
        self.extra = kwargs.get("additional_directories")
        self.root = Path(cwd)
        assert self.root.resolve() == Path.cwd()
        return NewSessionResponse(session_id="local-real-acp")

    async def prompt(self, session_id, prompt, **kwargs):
        if "--skills" in sys.argv:
            (root,) = self.extra
            path = Path(root) / ".agents/skills"
            content = "".join((folder / "resource").read_text() for folder in sorted(path.iterdir()))
            await self.conn.session_update(
                session_id, AgentMessageChunk(content=TextContentBlock(text=content))
            )
            return PromptResponse(stop_reason="end_turn")
        permission = await self.conn.request_permission(
            session_id,
            ToolCallProgress(tool_call_id="edit"),
            [PermissionOption(option_id="once", name="Once", kind="allow_once")],
        )
        assert permission.outcome.option_id == "once"
        assert "TRACKER_TEST_SECRET" not in os.environ
        content = "native task: " + self.root.name
        await self.conn.write_text_file(session_id, str(self.root / "result.txt"), content)
        assert (await self.conn.read_text_file(session_id, str(self.root / "result.txt"))).content == content
        if len(sys.argv) > 1:
            while not Path(sys.argv[1]).exists():
                await asyncio.sleep(0.05)
        await self.conn.session_update(session_id, AgentMessageChunk(content=TextContentBlock(text=content)))
        return PromptResponse(stop_reason="end_turn")

    async def cancel(self, session_id, **kwargs):
        pass


if __name__ == "__main__":
    asyncio.run(run_agent(LocalAgent()))
