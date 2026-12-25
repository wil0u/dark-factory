"""Publish a reviewed local run as a GitHub pull request, on the operator's explicit request.

The agent never publishes: this runs only from the operator's action in the interface, with the
source's token (Contents and Pull requests write). The token reaches git through environment
configuration, never its command line, and the user's own credential helpers are bypassed.
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import subprocess
from pathlib import Path

from . import worktrees
from .domain import FactoryError, Issue, now
from .local import local_environment
from .trackers import GitHubAdapter

PUBLISHABLE = {"awaiting_review", "reviewed"}
BODY_LIMIT = 60000


async def run_git(path: Path, *args: str, env: dict | None = None, secret: str = "") -> str:
    proc = await asyncio.create_subprocess_exec(
        "git",
        "-c",
        "core.hooksPath=" + os.devnull,
        "-c",
        "core.fsmonitor=false",
        "-C",
        str(path),
        *args,
        env=env or {**local_environment(), "GIT_TERMINAL_PROMPT": "0"},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), 300)
    except BaseException:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
        raise
    if proc.returncode:
        detail = stderr.decode("utf-8", "replace")
        if secret:
            detail = detail.replace(secret, "[REDACTED]")
        raise GitFailure(args[0], detail)
    return stdout.decode("utf-8", "replace")


class GitFailure(Exception):
    def __init__(self, command: str, detail: str):
        super().__init__(command)
        self.command, self.detail = command, detail


def remote_branch(base_ref: str, default_branch: str) -> str:
    """The remote branch a pull request targets, from the source's base reference."""
    if base_ref == "HEAD" or re.fullmatch(r"[0-9a-fA-F]{7,64}", base_ref):
        return default_branch
    for prefix in ("refs/heads/", "refs/remotes/origin/", "origin/"):
        if base_ref.startswith(prefix):
            return base_ref.removeprefix(prefix)
    return base_ref


def push_environment(clone_url: str, token: str) -> dict:
    origin = re.match(r"https://[^/]+/", clone_url)
    if not origin:
        raise FactoryError("publish_error", "The repository must be reachable over HTTPS")
    credentials = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        **local_environment(),
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never",
        # Same mechanism as actions/checkout: an HTTP header scoped to the host, set through the
        # environment; an empty credential.helper disables the user's stored credentials.
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": f"http.{origin.group(0)}.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {credentials}",
        "GIT_CONFIG_KEY_1": "credential.helper",
        "GIT_CONFIG_VALUE_1": "",
    }


def pull_request_body(issue: Issue, run: dict, number: str) -> str:
    summary = (run.get("final_message") or "").strip() or "_No summary from the agent._"
    if len(summary) > BODY_LIMIT:
        summary = summary[:BODY_LIMIT] + "\n\n_[truncated]_"
    return (
        f"Closes #{number}\n\n{summary}\n\n---\n"
        "Prepared by an agent with Dark Factory; reviewed and published by the operator."
    )


async def publish_pull_request(orchestrator, run_id: str) -> dict:
    # Serialized with operator decisions: a run cannot be resumed while it is being published.
    async with orchestrator.lock:
        return await publish_locked(orchestrator, run_id)


async def publish_locked(orchestrator, run_id: str) -> dict:
    run = orchestrator.store.get("runs", run_id)
    if not run:
        raise FactoryError("run_not_found", "Unknown run")
    item = orchestrator.store.get("issues", run["issue_id"])
    if not item or item.get("run_id") != run_id:
        raise FactoryError("not_publishable", "Only the latest run of a ticket can be published")
    if item["status"] not in PUBLISHABLE:
        raise FactoryError("not_publishable", "Publish a completed run awaiting review")
    if run.get("execution_mode") != "local":
        raise FactoryError("not_publishable", "Only local worktree runs can be published")
    if not run.get("workspace") or run.get("workspace_removed"):
        raise FactoryError("workspace_removed", "The worktree was cleaned up; nothing left to publish")
    entry = orchestrator.sources.get(run["source_id"])
    if not entry:
        raise FactoryError("source_unavailable", "Source configuration is not available")
    tracker = entry["workflow"].config.tracker
    if tracker.kind != "github":
        raise FactoryError("not_publishable", "Pull requests are only supported for GitHub sources")

    issue = Issue.model_validate(item["issue"])
    number = str((issue.native_ref or {}).get("number", ""))
    workspace = await worktrees.checked_snapshot(orchestrator, run)
    path = Path(workspace.path)

    try:
        expected = run["artifacts"]
        parent = expected["head_sha"]
        tree = expected["tree_sha"]
        if (await run_git(path, "rev-parse", f"{parent}^{{tree}}")).strip() != tree:
            await run_git(path, "add", "--all")
            if (await run_git(path, "write-tree")).strip() != tree:
                raise worktrees.stale_diff()
            await run_git(path, "commit", "--quiet", "-m", f"{issue.title} (#{number})")
            head = (await run_git(path, "rev-parse", "HEAD")).strip()
            # Push only the exact reviewed tree and history, even if an editor is still active.
            if (await run_git(path, "show", "-s", "--format=%T %P", head)).strip() != f"{tree} {parent}":
                raise worktrees.stale_diff()
            # Our own commit advances HEAD. Keep the bundle current, including for a retry
            # after a network failure, without importing unrelated edits into the review.
            run["artifacts"] = await orchestrator.backend_for(run).collect(
                None,
                workspace,
                orchestrator.store.directory / "artifacts" / run_id,
                expected_snapshot=(head, tree),
            )
            orchestrator.store.put("runs", run_id, run)
        else:
            head = parent
        ahead = int((await run_git(path, "rev-list", "--count", f"{run['base_sha']}..{head}")).strip())
    except GitFailure as exc:
        identity = "user.name" in exc.detail or "user.email" in exc.detail or "identity" in exc.detail
        raise FactoryError(
            "publish_error",
            "Configure git user.name and user.email to commit"
            if identity
            else f"Git {exc.command} failed in the worktree",
        ) from exc
    if ahead == 0:
        raise FactoryError("nothing_to_publish", "The run produced no change to publish")

    reference = tracker.provider.get("publish_token_ref") or tracker.provider.get("token_ref", "")
    token = orchestrator.secrets.resolve(reference)
    config = tracker.model_copy(update={"provider": {**tracker.provider, "token_ref": reference}})
    github = GitHubAdapter(config, orchestrator.secrets)
    try:
        repository = await github.scope()
        base = remote_branch(entry["source"].base_ref, repository["default_branch"])
        try:
            await run_git(
                path,
                "push",
                "--quiet",
                repository["clone_url"],
                f"{head}:refs/heads/{workspace.branch}",
                env=push_environment(repository["clone_url"], token),
                secret=token,
            )
        except GitFailure as exc:
            detail = exc.detail.lower()
            if "workflow" in detail:
                message = "Push refused: the change touches .github/workflows (token lacks Workflows write)"
            elif "403" in detail or "denied" in detail or "authentication" in detail:
                message = "Push refused: the token needs Contents read and write on this repository"
            elif "rejected" in detail or "non-fast-forward" in detail:
                message = "Push refused: the remote branch has diverged from the task branch"
            else:
                message = "Push to GitHub failed"
            raise FactoryError("publish_error", message) from exc
        pull = await github.open_pull_request(
            head=workspace.branch,
            base=base,
            title=issue.title,
            body=pull_request_body(issue, run, number),
        )
    finally:
        await github.close()

    run["pull_request"] = {
        "url": pull["html_url"],
        "number": pull["number"],
        "branch": workspace.branch,
        "base": base,
        "head_sha": head,
        "published_at": now(),
    }
    orchestrator.store.put("runs", run_id, run)
    if item["status"] == "awaiting_review":
        item.update(status="reviewed", decision_fingerprint=issue.fingerprint())
        orchestrator.store.put("issues", item["id"], item)
    await orchestrator.emit(
        {"event": "pull_request_published", "run_id": run_id, "issue_id": item["id"], **run["pull_request"]}
    )
    return run
