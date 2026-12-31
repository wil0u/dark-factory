from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

import yaml
from liquid import Environment, StrictUndefined
from pydantic import BaseModel, Field, ValidationError, field_validator

from .domain import FactoryError, Issue, digest


class TrackerConfig(BaseModel):
    kind: str = Field(min_length=1)
    provider: dict = Field(default_factory=dict)
    active_states: list[str]
    terminal_states: list[str]
    required_labels: list[str] = Field(default_factory=list)


class PollingConfig(BaseModel):
    interval_ms: int = Field(default=30000, ge=100)


class Hooks(BaseModel):
    after_create: str | None = None
    before_run: str | None = None
    after_run: str | None = None
    before_remove: str | None = None
    timeout_ms: int = Field(default=60000, gt=0, le=3600000)


class AgentConfig(BaseModel):
    max_turns: int = Field(default=20, gt=0)
    max_retry_backoff_ms: int = Field(default=300000, ge=1000)
    max_concurrent_agents: int = Field(default=2, gt=0)
    max_concurrent_agents_by_state: dict[str, int] = Field(default_factory=dict)
    handoff: Literal["local_review", "tracker_state"] = "local_review"
    read_timeout_ms: int = Field(default=30000, gt=0)
    turn_timeout_ms: int = Field(default=3600000, gt=0)
    stall_timeout_ms: int = 300000

    @field_validator("max_concurrent_agents_by_state", mode="before")
    @classmethod
    def valid_limits(cls, value):
        return {
            str(k).strip().lower(): int(v)
            for k, v in (value or {}).items()
            if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) > 0
        }


class WorkflowConfig(BaseModel):
    tracker: TrackerConfig
    polling: PollingConfig = Field(default_factory=PollingConfig)
    hooks: Hooks = Field(default_factory=Hooks)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    workspace: dict = Field(default_factory=dict)
    server: dict = Field(default_factory=dict)
    validation: list[list[str]] = Field(default_factory=list)
    validation_timeout_ms: int = Field(default=120000, gt=0)


def prompt_environment():
    env = Environment(undefined=StrictUndefined, strict_filters=True)
    env.add_filter("json", lambda value: json.dumps(value, ensure_ascii=False, allow_nan=False))
    return env


def render_prompt(body, context):
    try:
        text = prompt_environment().from_string(body).render(**context)
    except Exception as exc:
        raise FactoryError("template_render_error", str(exc)) from exc
    return text


class Workflow:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.config: WorkflowConfig
        self.body = ""
        self.hash = ""
        self.error: dict | None = None
        self.reload(initial=True)

    def reload(self, *, initial=False) -> bool:
        try:
            text = self.path.read_text(encoding="utf-8-sig")
            current_hash = digest(text)
            if self.hash == current_hash:
                self.error = None
                return False
            data, body = {}, text
            lines = text.splitlines()
            if lines and lines[0].strip() == "---":
                end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
                if end is None:
                    raise FactoryError("workflow_parse_error", "YAML front matter is not closed")
                data = yaml.safe_load("\n".join(lines[1:end]))
                if not isinstance(data, dict):
                    raise FactoryError("workflow_front_matter_not_a_map", "Front matter must be a mapping")
                body = "\n".join(lines[end + 1 :])
            if "codex" in data:
                raise FactoryError(
                    "obsolete_codex_config", "Use an ACP agent profile instead of codex settings"
                )
            config = WorkflowConfig.model_validate(data)
            self.config, self.body, self.hash = config, body.strip(), current_hash
            self.error = None
            return True
        except (OSError, yaml.YAMLError, ValidationError, FactoryError) as exc:
            error = (
                exc
                if isinstance(exc, FactoryError)
                else FactoryError(
                    "missing_workflow_file" if isinstance(exc, OSError) else "workflow_parse_error", str(exc)
                )
            )
            self.error = error.public()
            if initial:
                raise error from exc
            return False

    @property
    def prompt_template(self) -> str:
        return self.body or "You are working on {{ issue.identifier }}: {{ issue.title }}"

    def profile_parts(
        self, issue: dict | None, attempt: int | None, *, prompt: str | None, inherit_prompt: bool
    ) -> dict[str, str]:
        # Render each template once, in its own Liquid scope. Never evaluate text supplied by a ticket.
        parts = {}
        if not prompt or inherit_prompt:
            parts["source"] = self.prompt_template
        if prompt:
            parts["profile"] = prompt
        if issue is None:
            return parts
        context = dict(issue=issue, attempt=attempt)
        return {key: render_prompt(body, context) for key, body in parts.items()}

    def render(
        self, issue: Issue, attempt: int | None, *, prompt: str | None = None, inherit_prompt: bool = False
    ) -> str:
        parts = self.profile_parts(
            issue.model_dump(mode="json"), attempt, prompt=prompt, inherit_prompt=inherit_prompt
        )
        return "\n\n".join(parts.values())

    def eligible(self, issue: Issue) -> bool:
        tracker = self.config.tracker
        return (
            issue.dispatchable
            and issue.state.strip().lower() in normalize(tracker.active_states)
            and issue.state.strip().lower() not in normalize(tracker.terminal_states)
            and normalize(tracker.required_labels).issubset(set(issue.labels))
        )

    def terminal(self, issue: Issue) -> bool:
        return issue.state.strip().lower() in normalize(self.config.tracker.terminal_states)


def normalize(values: list[str]) -> set[str]:
    return {x.strip().lower() for x in values}


def expand_path(value: str, parent: Path) -> Path:
    path = Path(os.path.expandvars(value)).expanduser()
    return (path if path.is_absolute() else parent / path).resolve()
