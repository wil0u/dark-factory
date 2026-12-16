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


SECRET_REFERENCE = r"^(keyring:[A-Za-z0-9_.-]{1,100}|\$[A-Za-z_][A-Za-z0-9_]*)$"
ENV_NAME = r"^[A-Za-z_][A-Za-z0-9_]*$"

# Agents whose ACP adapter does not hand the session's MCP servers to the model.
MCP_UNSUPPORTED_COMMANDS = {"pi-acp"}


class McpServer(BaseModel):
    """An MCP server (stdio) the agent starts for its session, declared in the agent profile."""

    name: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    command: str = Field(min_length=1)
    args: list[str] = Field(default_factory=list)
    # Plain values, saved as they are: never put a token here.
    env: dict[str, str] = Field(default_factory=dict)
    # Variable name -> secret reference (keyring:name or $ENV_NAME), resolved at launch.
    secret_env: dict[str, str] = Field(default_factory=dict)

    @field_validator("command")
    @classmethod
    def command_required(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("MCP server command is required")
        return value.strip()

    @field_validator("env", "secret_env")
    @classmethod
    def valid_names(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not re.fullmatch(ENV_NAME, key) for key in value):
            raise ValueError("invalid environment variable name")
        return value

    @field_validator("secret_env")
    @classmethod
    def references_only(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not re.fullmatch(SECRET_REFERENCE, ref) for ref in value.values()):
            raise ValueError("secret_env values must be keyring:name or $ENV_NAME references")
        return value


class AgentProfile(BaseModel):
    id: str = "dcode"
    image: str = "localhost/dark-factory-dcode:0.1.0"
    command: list[str] = Field(default_factory=lambda: ["dcode", "--acp"])
    secret_env: dict[str, str] = Field(default_factory=dict)
    memory_mb: int = Field(default=4096, ge=256)
    cpus: float = Field(default=2, gt=0)
    pids: int = Field(default=512, ge=32)
    mcp_servers: list[McpServer] = Field(default_factory=list)

    @field_validator("command")
    @classmethod
    def command_required(cls, value: list[str]) -> list[str]:
        if not value or not value[0].strip():
            raise ValueError("agent command is required")
        return value

    @field_validator("mcp_servers")
    @classmethod
    def unique_mcp_names(cls, values: list[McpServer]) -> list[McpServer]:
        if len({v.name for v in values}) != len(values):
            raise ValueError("duplicate MCP server name")
        return values

    @property
    def forwards_mcp(self) -> bool:
        """False for agents known to ignore the MCP servers of their session."""
        return re.split(r"[\\/]", self.command[0])[-1].removesuffix(".exe") not in MCP_UNSUPPORTED_COMMANDS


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
