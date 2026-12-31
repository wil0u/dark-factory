import asyncio
import time
from types import SimpleNamespace

import pytest
from acp.schema import (
    AgentMessageChunk,
    AgentThoughtChunk,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
)

from dark_factory.agents import ACPClient, ACPSession
from dark_factory.config import AgentConfig
from dark_factory.domain import AgentProfile, FactoryError


class ChattyConnection:
    """Reports activity every 50 ms and never finishes its turn."""

    def __init__(self):
        self.session = None

    async def prompt(self, **kwargs):
        while True:
            self.session.client.last_activity = time.monotonic()
            await asyncio.sleep(0.05)


class QuickConnection:
    async def prompt(self, **kwargs):
        await asyncio.sleep(0.05)
        return SimpleNamespace(stop_reason="end_turn", usage=None)


def session_with(connection, **config):
    async def emit(event):
        pass

    session = ACPSession(None, "df-test", AgentProfile(), AgentConfig(**config), emit)
    session.conn, session.session_id = connection, "test-session"
    session.proc = SimpleNamespace(returncode=None)
    connection.session = session
    return session


async def test_turn_timeout_bounds_a_turn_that_keeps_reporting_activity():
    session = session_with(ChattyConnection(), turn_timeout_ms=600, stall_timeout_ms=300)
    started = time.monotonic()
    with pytest.raises(FactoryError) as error:
        await session.turn("work")
    assert error.value.code == "turn_timeout"
    assert error.value.retryable
    assert time.monotonic() - started < 2


async def test_stall_timeout_still_applies_to_silent_agents():
    connection = ChattyConnection()
    session = session_with(connection, turn_timeout_ms=10000, stall_timeout_ms=300)

    async def silent(**kwargs):
        await asyncio.Event().wait()

    connection.prompt = silent
    with pytest.raises(FactoryError) as error:
        await session.turn("work")
    assert error.value.code == "agent_stalled"


async def test_turn_that_completes_in_time_returns_its_text():
    session = session_with(QuickConnection(), turn_timeout_ms=5000)
    session.client.text = "done"
    assert await session.turn("work") == "done"


def text(value):
    return AgentMessageChunk(
        session_update="agent_message_chunk", content=TextContentBlock(type="text", text=value)
    )


async def test_agent_messages_build_the_report_without_flooding_the_activity_log():
    """Issue #12: streamed words were logged one by one and messages around a tool call were glued."""
    events = []

    async def emit(event):
        events.append(event)

    client = ACPClient(None, "df-test", emit)
    updates = [
        text("Je lis le workflow"),
        text(" (cwd déjà prêt)."),
        AgentThoughtChunk(
            session_update="agent_thought_chunk", content=TextContentBlock(type="text", text="secret")
        ),
        ToolCallStart(session_update="tool_call", tool_call_id="t1", title="Terminal", status="in_progress"),
        ToolCallProgress(session_update="tool_call_update", tool_call_id="t1", title="python -m unittest"),
        ToolCallProgress(session_update="tool_call_update", tool_call_id="t1", raw_output={"out": "..."}),
        ToolCallProgress(session_update="tool_call_update", tool_call_id="t1", status="completed"),
        text("Je place la règle."),
    ]
    for update in updates:
        await client.session_update("s", update)

    assert client.text == "Je lis le workflow (cwd déjà prêt).\n\nJe place la règle."
    logged = [(e["data"]["sessionUpdate"], e["data"].get("title"), e["data"].get("status")) for e in events]
    assert logged == [
        ("tool_call", "Terminal", "in_progress"),
        ("tool_call_update", "python -m unittest", None),
        ("tool_call_update", None, "completed"),
    ]


def test_unknown_agent_notifications_are_not_logged(caplog):
    import logging

    from acp import RequestError

    logger = logging.getLogger("acp.connection")
    message = "Unhandled error while handling notification method=%s"
    with caplog.at_level(logging.ERROR, logger="acp.connection"):
        for error in (RequestError.method_not_found("quota/status_update"), RequestError.internal_error()):
            try:
                raise error
            except RequestError as exc:
                logger.exception(message, "quota/status_update", exc_info=exc)
    # Only the internal error remains: real failures are still reported.
    assert [r.exc_info[1].code for r in caplog.records] == [-32603]


def test_unknown_skill_adapter():
    from dark_factory.skills import distribution

    with pytest.raises(FactoryError, match="discovery"):
        distribution(None, AgentProfile(skills=["guide"]), [], {})
