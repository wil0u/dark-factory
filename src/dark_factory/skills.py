"""Snapshot only the selected skills. The same bytes are hashed and delivered."""

import base64
from pathlib import Path

from .domain import FactoryError, digest


def read_skill(directory):
    root = Path(directory)
    try:
        if not root.is_absolute() or root.is_symlink() or not (root / "SKILL.md").is_file():
            raise ValueError("Expected an absolute skill directory containing SKILL.md")
        files = {}
        for file in sorted(root.rglob("*")):
            if file.is_symlink() or not file.resolve().is_relative_to(root.resolve()):
                raise ValueError("Skill links are forbidden")
            if file.is_dir():
                continue
            if not file.is_file():
                raise ValueError("Expected regular skill files")
            files[file.relative_to(root).as_posix()] = (
                base64.b64encode(file.read_bytes()).decode(),
                bool(file.stat().st_mode & 0o111),
            )
        if "SKILL.md" not in files:
            raise ValueError("Missing SKILL.md")
        return files
    except (OSError, ValueError, RuntimeError) as exc:
        raise FactoryError("invalid_skill", f"{directory}: {exc}") from exc


def selected(settings, profile, workflow_id):
    if not workflow_id:
        return profile.skills
    profiles = {p.id: p for p in settings.profiles}
    return dict.fromkeys(
        key
        for node in settings.workflows[workflow_id].steps.values()
        if node.profile
        for key in [*profiles[node.profile].skills, *node.skills]
    )


def fingerprints(settings, profile, workflow_id):
    ids = selected(settings, profile, workflow_id)
    for key in ids:
        if key not in settings.skills:
            raise FactoryError("invalid_skill", f"Unknown skill: {key}")
    return {key: digest(read_skill(settings.skills[key])) for key in ids}


def distribution(settings, profile, extra, approved):
    ids = dict.fromkeys([*profile.skills, *extra])
    if not ids:
        return {}
    command = Path(profile.command[0]).stem.lower()
    folder = {"codex-acp": ".agents", "claude-agent-acp": ".claude", "claude-code-acp": ".claude"}.get(
        command
    )
    if not folder:
        raise FactoryError(
            "skills_unsupported",
            f"{command}: skill discovery unverified. Use codex-acp or claude-agent-acp with additionalDirectories.",
        )
    files = {}
    for key in ids:
        snapshot = read_skill(settings.skills[key])
        if digest(snapshot) != approved.get(key):
            raise FactoryError("stale_skill", f"Skill {key} changed since approval")
        files.update({f"{folder}/skills/{key}/{path}": content for path, content in snapshot.items()})
    return files
