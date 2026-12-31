"""Guided source creation: the form in Configuration writes the workflow for the user."""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

from .config import TrackerConfig, Workflow
from .domain import AgentProfile, FactoryError, Settings, Source, check_color
from .local import local_environment
from .trackers import build_tracker

M365_COLUMNS = ["title_column", "description_column", "state_column", "labels_column", "assignee_column"]

KINDS = {
    "github": {
        "required": ["repository"],
        "optional": ["url"],
        "states": (["open"], ["closed"]),
        "filter": "active_labels",
    },
    "gitlab": {
        "required": ["url", "project", "board_id"],
        "optional": [],
        "states": (["opened"], ["closed"]),
        "filter": "active_columns",
    },
    "azure_devops": {
        "required": ["url", "project", "team", "board_id", "backlog_id"],
        # Where tickets created from the interface go; defaults: team area, first backlog type.
        "optional": ["work_item_type", "area_path", "iteration_path"],
        "states": None,  # Work item states depend on the process: the user gives them.
        "filter": "active_columns",
    },
    # Microsoft 365: the user's account (device code sign-in), states are the values of a column.
    "m365_excel": {
        "required": ["client_id", "file", "table"],
        "optional": ["tenant", "site", "id_column", *M365_COLUMNS],
        "states": None,
        "filter": "active_labels",
    },
    # A local Excel file (a SharePoint file synchronized by OneDrive): read-only, no secret.
    "excel_file": {
        "required": ["path"],
        "optional": ["table", "header_row", "me", "id_column", *M365_COLUMNS],
        "states": None,
        "filter": "active_labels",
        "secret": False,
    },
    "m365_list": {
        "required": ["client_id", "list"],
        "optional": ["tenant", "site", *M365_COLUMNS],
        "states": None,
        "filter": "active_labels",
    },
}

AGENTS = {
    "claude": AgentProfile(
        id="claude", image="localhost/dark-factory-claude:0.1.0", command=["claude-agent-acp"]
    ),
    "antigravity": AgentProfile(
        id="antigravity", image="localhost/dark-factory-antigravity:0.1.0", command=["agy", "acp"]
    ),
    "dcode": AgentProfile(),
}

PROMPT = """Implement {{ issue.identifier }}: {{ issue.title }}

{{ issue.description }}

Follow the repository's instructions (README, CLAUDE.md, AGENTS.md...) and validate the
changes. Work locally in this workspace: do not publish branches, modify tickets or create
external resources. Summarize what you changed, what you checked and what remains to verify.
"""


def github_repository(value: str) -> str:
    """Accepts owner/name or a pasted https/ssh URL of the repository."""
    text = value.strip().removesuffix("/").removesuffix(".git")
    match = re.fullmatch(r"(?:https?://[^/]+/|git@[^:]+:)?([^/\s]+/[^/\s]+)", text)
    return match.group(1) if match else text


def clean_list(values: list[str]) -> list[str]:
    return [value.strip() for value in values if value.strip()]


def source_profile(settings: Settings, agent: str) -> AgentProfile:
    profile = next((p for p in settings.profiles if p.id == agent), AGENTS.get(agent))
    if profile is None:
        raise FactoryError("profile_not_found", f"Profil ACP indisponible : {agent}")
    return profile


class SourceDraft(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    kind: Literal["github", "gitlab", "azure_devops", "m365_excel", "m365_list", "excel_file"]
    repository: str = Field(min_length=1, description="Local Git repository the agent works in")
    base_ref: str = Field(default="HEAD", min_length=1, max_length=200)
    default_workflow: str | None = None
    agent: str = Field(default="claude", min_length=1)
    # None only for a source without a secret (a local Excel file).
    token_name: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,100}$")
    token: str | None = Field(default=None, max_length=16000)
    provider: dict[str, str | int] = Field(default_factory=dict)
    active_states: list[str] = Field(default_factory=list)
    terminal_states: list[str] = Field(default_factory=list)
    active_filter: list[str] = Field(default_factory=list)
    color: str | None = None
    auto_approve_labels: list[str] = Field(default_factory=list, max_length=20)

    def resolve_profile(self, settings: Settings) -> AgentProfile:
        if self.default_workflow is not None and self.default_workflow not in settings.workflows:
            raise FactoryError("workflow_not_found", f"Workflow introuvable : {self.default_workflow}")
        return source_profile(settings, self.agent)

    @field_validator("color", mode="before")
    @classmethod
    def valid_color(cls, value) -> str | None:
        return check_color(value)

    @field_validator("active_states", "terminal_states", "active_filter")
    @classmethod
    def strip_values(cls, value: list[str]) -> list[str]:
        return clean_list(value)

    @field_validator("auto_approve_labels")
    @classmethod
    def valid_auto_approve_labels(cls, value: list[str]) -> list[str]:
        return Source.normalized_auto_approve_labels(value)

    @field_validator("token")
    @classmethod
    def empty_token_is_none(cls, value: str | None) -> str | None:
        return value.strip() or None if value else None

    def tracker(self) -> TrackerConfig:
        spec = KINDS[self.kind]
        provider = {}
        for key in spec["required"] + spec["optional"]:
            value = self.provider.get(key)
            if isinstance(value, str):
                value = value.strip()
            if self.kind == "github" and key == "repository" and isinstance(value, str):
                value = github_repository(value)
            if value not in (None, ""):
                provider[key] = value
        missing = [key for key in spec["required"] if key not in provider]
        if missing:
            raise FactoryError(
                "tracker_config_error", "Missing provider configuration: " + ", ".join(missing)
            )
        if self.secret:
            if not self.token_name:
                raise FactoryError("tracker_config_error", "A secret name is required for this source")
            provider["token_ref"] = f"keyring:{self.token_name}"
        provider[spec["filter"]] = self.active_filter
        active, terminal = self.active_states, self.terminal_states
        if spec["states"] and not active:
            active = spec["states"][0]
        if spec["states"] and not terminal:
            terminal = spec["states"][1]
        if not active or not terminal:
            raise FactoryError("tracker_config_error", "Active and terminal states are required")
        return TrackerConfig(
            kind=self.kind, provider=provider, active_states=active, terminal_states=terminal
        )

    @property
    def secret(self) -> bool:
        """Whether the source reads a token from the vault."""
        return KINDS[self.kind].get("secret", True)

    def workflow_text(self) -> str:
        front = {
            "tracker": self.tracker().model_dump(exclude={"required_labels"}),
            "polling": {"interval_ms": 30000},
            "agent": {"handoff": "local_review", "max_turns": 20},
            "validation": [],
        }
        return "---\n" + yaml.safe_dump(front, sort_keys=False, allow_unicode=True) + "---\n" + PROMPT


class DraftSecrets:
    """Resolves the token typed in the form before it is saved, else the system vault."""

    def __init__(self, draft: SourceDraft, vault):
        self.draft, self.vault = draft, vault

    def resolve(self, reference: str) -> str:
        if self.draft.token and reference == f"keyring:{self.draft.token_name}":
            return self.draft.token
        return self.vault.resolve(reference)


async def check_source(draft: SourceDraft, vault) -> dict:
    config = draft.tracker()
    adapter = build_tracker(config, DraftSecrets(draft, vault))
    try:
        user = await adapter.current_user()
        boards = await adapter.boards()
        issues = await adapter.fetch_issues_by_states(config.active_states)
    finally:
        await adapter.close()
    return {
        "user": user,
        "boards": boards,
        "issues": len(issues),
        "dispatchable": sum(1 for issue in issues if issue.dispatchable),
    }


def verify_repository(path: Path, base_ref: str):
    git = shutil.which("git")
    if not git:
        raise FactoryError("git_missing", "Git is not installed")
    if not path.is_dir():
        raise FactoryError("repository_not_found", f"Local repository not found: {path}")
    result = subprocess.run(
        [git, "-C", str(path), "rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}"],
        capture_output=True,
        env=local_environment(),
        timeout=30,
    )
    if result.returncode != 0:
        raise FactoryError(
            "invalid_repository", f"Not a Git repository or unknown base branch: {path} ({base_ref})"
        )
    verify_ref_case(git, path, base_ref)


def verify_ref_case(git: str, path: Path, base_ref: str):
    """Reject "Dev" for "dev": case-insensitive file systems resolve it today, packed refs will not."""
    if base_ref == "HEAD" or re.fullmatch(r"[0-9a-fA-F]{7,64}", base_ref):
        return
    listed = subprocess.run(
        [git, "-C", str(path), "for-each-ref", "--format=%(refname)"],
        capture_output=True,
        text=True,
        env=local_environment(),
        timeout=30,
    ).stdout.split()
    names = set()
    for ref in listed:
        names.add(ref)
        for prefix in ("refs/heads/", "refs/remotes/", "refs/tags/"):
            if ref.startswith(prefix):
                names.add(ref.removeprefix(prefix))
    if base_ref in names:
        return
    similar = sorted(name for name in names if name.lower() == base_ref.lower())
    if similar:
        raise FactoryError(
            "invalid_base_ref", f"Base branch {base_ref!r} does not exist; did you mean {similar[0]!r}?"
        )


async def create_source(draft: SourceDraft, orchestrator, directory: Path) -> Settings:
    if orchestrator.demo:
        raise FactoryError("demo_disabled", "Sources cannot be added in demonstration mode")
    settings: Settings = orchestrator.settings
    if any(source.id == draft.id for source in settings.sources):
        raise FactoryError("source_exists", f"A source named {draft.id} already exists")
    if orchestrator.running:
        raise FactoryError("runs_active", "Stop active runs before changing connections")
    selected = draft.resolve_profile(settings)
    repository = Path(draft.repository).expanduser().resolve()
    await asyncio.to_thread(verify_repository, repository, draft.base_ref)
    text = draft.workflow_text()
    if draft.secret and not draft.token:
        orchestrator.secrets.resolve(f"keyring:{draft.token_name}")  # Fails clearly if absent.

    path = directory / "workflows" / f"{draft.id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    try:
        Workflow(path)  # The generated file must load like a hand-written one.
    except FactoryError:
        path.unlink(missing_ok=True)
        raise
    if draft.secret and draft.token:
        orchestrator.secrets.save(draft.token_name, draft.token)

    profiles = list(settings.profiles)
    if not any(profile.id == draft.agent for profile in profiles):
        profiles.append(selected)
    source = Source(
        id=draft.id,
        source_config=str(path),
        repository=str(repository),
        base_ref=draft.base_ref,
        profile=draft.agent,
        default_workflow=draft.default_workflow,
        color=draft.color,
        auto_approve_labels=draft.auto_approve_labels,
    )
    updated = settings.model_copy(update={"sources": [*settings.sources, source], "profiles": profiles})
    try:
        await orchestrator.save_settings(Settings.model_validate(updated.model_dump()))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    if draft.secret:
        orchestrator.store.add_secret_name(draft.token_name)
    return orchestrator.settings


class SourceUpdate(BaseModel, extra="forbid"):
    color: str | None = None

    @field_validator("color", mode="before")
    @classmethod
    def valid_color(cls, value) -> str | None:
        return check_color(value)


async def update_source(source_id: str, update: SourceUpdate, orchestrator) -> Settings:
    return await orchestrator.update_source_color(source_id, update.color)
