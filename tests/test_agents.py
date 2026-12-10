import asyncio
import time
from types import SimpleNamespace

import pytest

from dark_factory.agents import ACPSession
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
