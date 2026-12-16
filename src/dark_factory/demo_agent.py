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
    SessionMode,
    SessionModeState,
    SetSessionConfigOptionResponse,
    SetSessionModeResponse,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
)

DEMO_PLAN = """## Approche

Ajouter une fonction `greet` dans un nouveau module `greetings.py`, sans toucher au reste du dépôt.

## Fichiers

- `greetings.py` : la fonction `greet(name)`, qui refuse un nom vide.
- `test_greetings.py` : les tests unitaires.

## Étapes

1. Écrire `greet`, qui retire les espaces autour du nom et renvoie `Hello, <nom>!`.
2. Lever `ValueError` si le nom est vide.
3. Ajouter deux tests : un nom valide, un nom vide.

## Risques

Aucun : le module est nouveau. Plan de démonstration, sans modèle distant."""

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
        self.modes = {}
        self.model = "demo-standard"

    def on_connect(self, conn):
        self.conn = conn

    async def initialize(self, protocol_version, **kwargs):
        return InitializeResponse(protocol_version=1)

    async def new_session(self, cwd, **kwargs):
        session_id = uuid4().hex
        self.modes[session_id] = "code"
        modes = SessionModeState(
            current_mode_id="code",
            available_modes=[SessionMode(id="code", name="Code"), SessionMode(id="plan", name="Plan")],
        )
        return NewSessionResponse(
            session_id=session_id, modes=modes, config_options=model_options(self.model)
        )

    async def set_session_mode(self, mode_id, session_id, **kwargs):
        self.modes[session_id] = mode_id
        return SetSessionModeResponse()

    async def set_config_option(self, config_id, session_id, value, **kwargs):
        if config_id != "model" or value not in MODELS:
            raise ValueError("Unknown option")
        self.model = value
        return SetSessionConfigOptionResponse(config_options=model_options(self.model))

    async def prompt(self, session_id, prompt, **kwargs):
        if self.modes.get(session_id) == "plan":
            return await self.plan(session_id)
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

    async def plan(self, session_id):
        """Plan mode: reads, never writes."""
        await self.conn.session_update(
            session_id,
            ToolCallStart(
                tool_call_id="demo-read",
                title="Simulation : lire README.md",
                kind="read",
                status="in_progress",
            ),
        )
        await asyncio.sleep(0.5)
        await self.conn.session_update(
            session_id, ToolCallProgress(tool_call_id="demo-read", status="completed")
        )
        await self.conn.session_update(
            session_id, AgentMessageChunk(content=TextContentBlock(text=DEMO_PLAN))
        )
        return PromptResponse(stop_reason="end_turn")

    async def cancel(self, session_id, **kwargs):
        pass


def main(path=None):
    asyncio.run(run_agent(DemoAgent(path or sys.argv[1])))


if __name__ == "__main__":
    main()
