"""Deterministic demonstration, never runs model-generated or repository-provided code."""

import asyncio
import sys
from pathlib import Path
from uuid import uuid4

from acp import Agent, InitializeResponse, NewSessionResponse, PromptResponse, run_agent
from acp.schema import (
    AgentMessageChunk,
    SessionConfigOptionSelect,
    SessionConfigSelectOption,
    SetSessionConfigOptionResponse,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
)

# Simulated models, to show model choice over ACP without any remote model.
MODELS = {"demo-standard": "Démo standard", "demo-rapide": "Démo rapide"}


def model_options(current):
    return [
        SessionConfigOptionSelect(
            id="model",
            name="Modèle",
            category="model",
            current_value=current,
            options=[SessionConfigSelectOption(value=k, name=v) for k, v in MODELS.items()],
        )
    ]


class DemoAgent(Agent):
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.model = "demo-standard"

    def on_connect(self, conn):
        self.conn = conn

    async def initialize(self, protocol_version, **kwargs):
        return InitializeResponse(protocol_version=1)

    async def new_session(self, cwd, **kwargs):
        return NewSessionResponse(session_id=uuid4().hex, config_options=model_options(self.model))

    async def set_config_option(self, config_id, session_id, value, **kwargs):
        if config_id != "model" or value not in MODELS:
            raise ValueError("Unknown option")
        self.model = value
        return SetSessionConfigOptionResponse(config_options=model_options(self.model))

    async def prompt(self, session_id, prompt, **kwargs):
        await self.conn.session_update(
            session_id,
            ToolCallStart(
                tool_call_id="demo-edit",
                title="Simulation : ajouter une fonction de salutation",
                kind="edit",
                status="in_progress",
            ),
        )
        await asyncio.sleep(0.7)
        (self.path / "greetings.py").write_text(
            "def greet(name: str) -> str:\n    name = name.strip()\n    if not name:\n"
            '        raise ValueError("A name is required")\n    return f"Hello, {name}!"\n',
            encoding="utf-8",
        )
        (self.path / "test_greetings.py").write_text(
            "import unittest\nfrom greetings import greet\n\nclass GreetingTests(unittest.TestCase):\n"
            '    def test_name(self):\n        self.assertEqual(greet(" Ada "), "Hello, Ada!")\n'
            '    def test_empty(self):\n        with self.assertRaises(ValueError):\n            greet(" ")\n',
            encoding="utf-8",
        )
        await self.conn.session_update(
            session_id, ToolCallProgress(tool_call_id="demo-edit", status="completed")
        )
        await self.conn.session_update(
            session_id,
            AgentMessageChunk(
                content=TextContentBlock(
                    text="Démonstration ACP terminée. Une fonction greet et deux tests ont été ajoutés. "
                    "Examinez le diff avant de valider. Aucun modèle distant ni board réel n'a été utilisé."
                )
            ),
        )
        return PromptResponse(stop_reason="end_turn")

    async def cancel(self, session_id, **kwargs):
        pass


def main(path=None):
    asyncio.run(run_agent(DemoAgent(path or sys.argv[1])))


if __name__ == "__main__":
    main()
