from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, get_args

from pydantic import BaseModel, Field, field_validator, model_validator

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
    # Only a tracker can establish that a ticket is free. Keep this transient
    # board hint out of stored approvals and their fingerprints.
    unassigned: bool = Field(default=False, exclude=True)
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
    skills: list[str] = Field(default_factory=list)
    id: str = "dcode"
    image: str = "localhost/dark-factory-dcode:0.1.0"
    command: list[str] = Field(default_factory=lambda: ["dcode", "--acp"])
    secret_env: dict[str, str] = Field(default_factory=dict)
    memory_mb: int = Field(default=4096, ge=256)
    cpus: float = Field(default=2, gt=0)
    pids: int = Field(default=512, ge=32)
    mcp_servers: list[McpServer] = Field(default_factory=list)
    # Models offered in the interface, on top of those the agent announces over ACP.
    models: list[str] = Field(default_factory=list)
    default_model: str | None = None
    # Arguments that select a model on the command line, such as ["--model", "{model}"].
    # Without them, the model is chosen through the agent's ACP "model" option.
    model_arg: list[str] = Field(default_factory=list)
    prompt: str | None = None
    inherit_prompt: bool = False

    @model_validator(mode="after")
    def migrate_ticket_actions(self):
        # Older profiles named a workflow in the MCP arguments and delegated the plan heading.
        for server in self.mcp_servers:
            for index, arg in enumerate(server.args[:-1]):
                if arg != "--ticket-action":
                    continue
                legacy = server.args[index + 1]
                if legacy == "refine":
                    server.args[index + 1] = "update_description"
                    if self.prompt:
                        self.prompt = self.prompt.replace("refine_ticket", "update_description")
                elif legacy == "plan":
                    server.args[index + 1] = "add_comment"
                    if self.prompt:
                        self.prompt = self.prompt.replace("publish_plan", "add_comment").replace(
                            "Le serveur ajoute le titre et publie le commentaire sur le ticket en cours.",
                            "Le commentaire est publié tel quel sur le ticket en cours.",
                        )
                        self.prompt += (
                            "\nCommence content par le titre Markdown exact « ## Plan d’implémentation proposé »"
                            " suivi d’une ligne vide puis du plan."
                        )
        return self

    @property
    def ticket_actions(self) -> set[str]:
        return {
            server.args[index + 1]
            for server in self.mcp_servers
            for index, arg in enumerate(server.args[:-1])
            if arg == "--ticket-action"
        }

    @field_validator("prompt")
    @classmethod
    def blank_prompt_inherits_workflow(cls, value: str | None) -> str | None:
        return value if value and value.strip() else None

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


HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def check_color(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise FactoryError("invalid_color", "Source color must be a #RRGGBB hex value")
    cleaned = value.strip()
    if not cleaned:
        return None
    if not HEX_COLOR.fullmatch(cleaned):
        raise FactoryError("invalid_color", "Source color must be a #RRGGBB hex value")
    return cleaned.lower()


class AutoLaunchRule(BaseModel):
    tag: str
    profile: str | None = None

    @field_validator("tag")
    @classmethod
    def exact_tag(cls, value: str) -> str:
        value = value.strip().lower()
        if not value or "," in value or "*" in value or len(value) > 100:
            raise ValueError(
                "Tags must be exact, nonempty, at most 100 characters, without commas or wildcards"
            )
        return value


class Source(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    source_config: str
    repository: str
    base_ref: str = "HEAD"
    profile: str = "dcode"
    default_workflow: str | None = None
    color: str | None = None
    auto_approve_labels: list[str] = Field(default_factory=list, max_length=20)
    auto_launch_rules: list[AutoLaunchRule] = Field(default_factory=list, max_length=20)

    @model_validator(mode="before")
    @classmethod
    def read_legacy_config(cls, data):
        if not isinstance(data, dict) or "workflow" not in data:
            return data
        if "source_config" in data and data["source_config"] != data["workflow"]:
            raise ValueError("Les chemins source_config et workflow sont différents.")
        data = data.copy()
        data["source_config"] = data.pop("workflow")
        return data

    def fingerprint_data(self, *, exclude=None):
        # Keep existing launch approvals and automatic retry keys valid across the rename.
        data = self.model_dump(exclude=exclude)
        data["workflow"] = data.pop("source_config")
        return data

    @property
    def launch_target(self):
        return f"workflow:{self.default_workflow}" if self.default_workflow else self.profile

    @property
    def launch_rules(self) -> list[AutoLaunchRule]:
        rules = list(self.auto_launch_rules)
        tags = {rule.tag for rule in rules}
        return rules + [AutoLaunchRule(tag=tag) for tag in self.auto_approve_labels if tag not in tags]

    def resolve_launch(self, labels: list[str]) -> tuple[str | None, list[str]]:
        wanted = {label.strip().lower() for label in labels}
        rules = [rule for rule in self.launch_rules if rule.tag in wanted]
        profiles = {rule.profile or self.launch_target for rule in rules}
        if len(profiles) > 1:
            raise FactoryError(
                "auto_launch_conflict",
                "Les tags correspondent à plusieurs profils ACP : " + ", ".join(sorted(profiles)),
            )
        return next(iter(profiles), None), sorted({rule.tag for rule in rules})

    @field_validator("auto_launch_rules")
    @classmethod
    def unique_tags(cls, rules: list[AutoLaunchRule]) -> list[AutoLaunchRule]:
        if len({rule.tag for rule in rules}) != len(rules):
            raise ValueError("Duplicate automatic launch tag")
        return rules

    @field_validator("color", mode="before")
    @classmethod
    def valid_color(cls, value: Any) -> str | None:
        return check_color(value)

    @field_validator("auto_approve_labels")
    @classmethod
    def normalized_auto_approve_labels(cls, value: list[str]) -> list[str]:
        cleaned: set[str] = set()
        for raw in value:
            label = raw.strip().lower()
            if not label:
                continue
            if "," in label or "*" in label or len(label) > 100:
                raise ValueError(
                    "auto_approve_labels must be exact tags of at most 100 characters, "
                    "without commas or wildcards"
                )
            cleaned.add(label)
        return sorted(cleaned)

    def matching_auto_approve_label(self, labels: list[str]) -> str | None:
        issue_labels = {label.strip().lower() for label in labels if label.strip()}
        for rule in self.launch_rules:
            if rule.tag in issue_labels:
                return rule.tag
        return None


class Settings(BaseModel):
    skills: dict[str, str] = Field(default_factory=dict)

    workflows_yaml: str = ""

    execution_mode: Literal["local", "podman"] = "local"
    sources: list[Source] = Field(default_factory=list)
    profiles: list[AgentProfile] = Field(default_factory=lambda: [AgentProfile()])
    max_concurrent_agents: int = Field(default=2, ge=1, le=32)
    distribution: str = "DarkFactory"

    @field_validator("skills")
    @classmethod
    def skill_ids(cls, values):
        if any(not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*", key) for key in values):
            raise ValueError("Invalid skill ID")
        return values

    def validate_skills(self):
        from .skills import read_skill

        for path in self.skills.values():
            read_skill(path)
        self.validate_skill_references()

    def validate_skill_references(self):
        for profile in self.profiles:
            for key in profile.skills:
                if key not in self.skills:
                    raise FactoryError("invalid_skill", f"{profile.id}: unknown skill {key}")

    @property
    def workflows(self):
        from .workflow_engine import FUNCTIONS
        from .workflow_models import load_workflows

        self.validate_skill_references()
        return load_workflows(
            self.workflows_yaml,
            frozenset(p.id for p in self.profiles),
            frozenset(FUNCTIONS),
            frozenset(self.skills),
        )

    @property
    def used_profiles(self):
        used = {source.profile for source in self.sources}
        targets = {rule.profile for source in self.sources for rule in source.launch_rules if rule.profile}
        targets.update(source.launch_target for source in self.sources if source.default_workflow)
        for name, flow in self.workflows.items():
            if "workflow:" + name in targets:
                targets.remove("workflow:" + name)
                used.update(node.profile for node in flow.steps.values() if node.profile)
        return used | targets

    @field_validator("profiles", "sources")
    @classmethod
    def unique_ids(cls, values):
        if len({v.id for v in values}) != len(values):
            raise ValueError("duplicate configuration ID")
        return values
