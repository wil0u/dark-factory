from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, get_args

from pydantic import BaseModel, Field, field_validator

# Every status a stored run may have. Issues (tracked tickets) mirror their run's status,
# plus the states that only exist before or after a run.
RunStatus = Literal[
    "queued", "running", "retrying", "awaiting_review", "completed", "failed", "interrupted", "stale"
]
IssueStatus = Literal[RunStatus, "detected", "ignored", "reviewed"]
RUN_STATUSES = frozenset(get_args(RunStatus))
ISSUE_STATUSES = RUN_STATUSES | {"detected", "ignored", "reviewed"}


def now() -> str:
    return datetime.now(UTC).isoformat()


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def workspace_key(identifier: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]", "_", identifier)
    if clean in {"", ".", ".."} or clean != identifier or len(clean) > 100:
        clean = clean[:100].strip(".") + "_" + digest(identifier)[:16]
    return clean


class FactoryError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False, retry_after: float = 0):
        super().__init__(message)
        self.code, self.message = code, message
        self.retryable, self.retry_after = retryable, retry_after

    def public(self) -> dict:
        return {"code": self.code, "message": self.message, "retryable": self.retryable}


class Issue(BaseModel):
    id: str
    identifier: str
    title: str
    state: str
    dispatchable: bool
    description: str | None = None
    priority: int | None = None
    native_ref: dict[str, Any] | None = None
    branch_name: str | None = None
    url: str | None = None
    board_url: str | None = None
    assignee_id: str | None = None
    labels: list[str] = Field(default_factory=list)
    blocked_by: list[dict] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @field_validator("id", "identifier", "title", "state")
    @classmethod
    def nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("required issue fields cannot be blank")
        return value.strip()

    @field_validator("labels")
    @classmethod
    def normalized_labels(cls, value: list[str]) -> list[str]:
        return sorted({label.strip().lower() for label in value if label.strip()})

    def fingerprint(self) -> str:
        # Cosmetic timestamps do not invalidate an operator's decision.
        return digest(self.model_dump(exclude={"updated_at", "created_at", "board_url", "native_ref"}))


class TrackerAdapter(Protocol):
    """Read contract of every tracker.

    Optional, when `can_create` is true: `create_issue(title, description, labels) -> Issue`,
    called only on an explicit operator action, and `check_write() -> {ready, message}` for doctor.
    """

    async def current_user(self) -> dict: ...
    async def boards(self) -> list[dict]: ...
    async def fetch_issues_by_states(self, states: list[str]) -> list[Issue]: ...
    async def fetch_issues_by_ids(self, ids: list[str]) -> list[Issue]: ...
    async def close(self) -> None: ...


class Workspace(BaseModel):
    key: str
    path: str
    base_sha: str
    created_now: bool = False
    branch: str | None = None
    repository: str | None = None


class AgentProfile(BaseModel):
    id: str = "dcode"
    image: str = "localhost/dark-factory-dcode:0.1.0"
    command: list[str] = Field(default_factory=lambda: ["dcode", "--acp"])
    secret_env: dict[str, str] = Field(default_factory=dict)
    memory_mb: int = Field(default=4096, ge=256)
    cpus: float = Field(default=2, gt=0)
    pids: int = Field(default=512, ge=32)
    # Models offered in the interface, on top of those the agent announces over ACP.
    models: list[str] = Field(default_factory=list)
    default_model: str | None = None
    # Arguments that select a model on the command line, such as ["--model", "{model}"].
    # Without them, the model is chosen through the agent's ACP "model" option.
    model_arg: list[str] = Field(default_factory=list)

    @field_validator("command")
    @classmethod
    def command_required(cls, value: list[str]) -> list[str]:
        if not value or not value[0].strip():
            raise ValueError("agent command is required")
        return value

    @field_validator("models")
    @classmethod
    def valid_models(cls, value: list[str]) -> list[str]:
        models = list(dict.fromkeys(m.strip() for m in value if m.strip()))
        for model in models:
            check_model(model)
        return models

    @field_validator("default_model")
    @classmethod
    def valid_default(cls, value: str | None) -> str | None:
        return check_model(value.strip()) if value and value.strip() else None

    @field_validator("model_arg")
    @classmethod
    def model_placeholder(cls, value: list[str]) -> list[str]:
        if value and not any("{model}" in arg for arg in value):
            raise ValueError("model_arg must contain {model}")
        return value

    def with_model(self, model: str | None) -> AgentProfile:
        """The profile whose command selects `model`, when the model is passed as an argument."""
        if not model or not self.model_arg:
            return self
        args = [arg.replace("{model}", model) for arg in self.model_arg]
        return self.model_copy(update={"command": [*self.command, *args]})


def check_model(value: str) -> str:
    # A model ends up in a command line or an ACP request: no spaces, quotes or control characters.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}", value):
        raise ValueError("invalid model name")
    return value


class Source(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    workflow: str
    repository: str
    base_ref: str = "HEAD"
    profile: str = "dcode"


class Settings(BaseModel):
    execution_mode: Literal["local", "podman"] = "local"
    sources: list[Source] = Field(default_factory=list)
    profiles: list[AgentProfile] = Field(default_factory=lambda: [AgentProfile()])
    max_concurrent_agents: int = Field(default=2, ge=1, le=32)
    distribution: str = "DarkFactory"

    @field_validator("profiles", "sources")
    @classmethod
    def unique_ids(cls, values):
        if len({v.id for v in values}) != len(values):
            raise ValueError("duplicate configuration ID")
        return values
