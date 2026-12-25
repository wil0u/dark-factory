import asyncio
import base64
import json
import subprocess
from pathlib import Path

import httpx
import pytest
from conftest import response
from test_sources import Vault

from dark_factory import publish, worktrees
from dark_factory.config import Workflow
from dark_factory.domain import FactoryError, Issue, Settings, Source
from dark_factory.local import LocalBackend
from dark_factory.store import Store
from dark_factory.trackers import GitHubAdapter

GIT = ["-c", "user.name=Ada", "-c", "user.email=ada@example.com"]


def git(path, *args):
    return subprocess.run(
        ["git", "-C", str(path), *GIT, *args], check=True, capture_output=True, text=True
    ).stdout


class FakeOrchestrator:
    def __init__(self, store, entry, backend, secrets):
        self.store, self.sources, self.backend, self.secrets = store, {"app": entry}, backend, secrets
        self.lock = asyncio.Lock()
        self.events = []

    def backend_for(self, run):
        return self.backend

    async def emit(self, event):
        self.events.append(event)


@pytest.fixture
async def setup(tmp_path, monkeypatch):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "dev", str(remote)], check=True)
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "dev", str(repo)], check=True)
    git(repo, "config", "user.name", "Ada")  # Commits use the operator's own Git identity.
    git(repo, "config", "user.email", "ada@example.com")
    (repo / "README.md").write_text("hello\n")
    git(repo, "add", "README.md")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "push", "-q", str(remote), "dev")
    base = git(repo, "rev-parse", "HEAD").strip()
    backend = LocalBackend(tmp_path / "data", Settings(), "ns")
    workspace = await backend.prepare(
        "key-1", Source(id="app", workflow="unused", repository=str(repo)), base
    )
    worktree = Path(workspace.path)
    (worktree / "greet.py").write_text("def greet(name):\n    return f'Hello {name}'\n")

    workflow = tmp_path / "WORKFLOW.md"
    workflow.write_text(
        "---\ntracker:\n  kind: github\n  provider:\n    repository: octo/app\n"
        "    token_ref: keyring:github-app\n  active_states: [open]\n  terminal_states: [closed]\n---\n"
    )
    store = Store(tmp_path / "data")
    issue = Issue(
        id="gh:x:77:4",
        identifier="GH-x-77-4",
        title="Add greet",
        state="open",
        dispatchable=True,
        native_ref={"repository": "octo/app", "repository_id": "77", "number": "4"},
    )
    store.put(
        "issues",
        issue.id,
        {
            "id": issue.id,
            "status": "awaiting_review",
            "run_id": "run1",
            "issue": issue.model_dump(mode="json"),
        },
    )
    artifacts = await backend.collect(None, workspace, store.directory / "artifacts/run1")
    store.put(
        "runs",
        "run1",
        {
            "id": "run1",
            "issue_id": issue.id,
            "source_id": "app",
            "execution_mode": "local",
            "artifacts": artifacts,
            "status": "awaiting_review",
            "base_sha": base,
            "workspace_key": "key-1",
            "workspace": workspace.model_dump(),
            "final_message": "Added greet() with tests.",
        },
    )
    source = type("Source", (), {"base_ref": "dev"})()
    entry = {"workflow": Workflow(workflow), "source": source}
    orchestrator = FakeOrchestrator(store, entry, backend, Vault({"github-app": "write-token"}))

    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer write-token"
        if request.url.path == "/repos/octo/app":
            return response(
                request,
                {
                    "id": 77,
                    "full_name": "octo/app",
                    "html_url": "https://github.com/octo/app",
                    "clone_url": "https://github.com/octo/app.git",
                    "default_branch": "dev",
                    "owner": {"login": "octo"},
                },
            )
        if request.url.path == "/user":
            return response(request, {"id": 9, "login": "ada"})
        if request.url.path == "/repos/octo/app/pulls" and request.method == "GET":
            assert request.url.params["head"] == "octo:dark-factory/ns/key-1"
            return response(request, [p for p in pulls])
        if request.url.path == "/repos/octo/app/pulls" and request.method == "POST":
            body = json.loads(request.content)
            pulls.append({"number": 12, "html_url": "https://github.com/octo/app/pull/12", **body})
            return response(request, pulls[-1], 201)
        raise AssertionError(str(request.url))

    pulls = []
    monkeypatch.setattr(
        publish,
        "GitHubAdapter",
        lambda config, secrets: GitHubAdapter(config, secrets, httpx.MockTransport(handler)),
    )
    real_env = publish.push_environment

    def local_push(clone_url, token):
        env = real_env(clone_url, token)
        assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
        assert base64.b64decode(env["GIT_CONFIG_VALUE_0"].split()[-1]) == b"x-access-token:write-token"
        # Send the HTTPS push to the local bare repository instead of GitHub.
        return {
            **env,
            "GIT_CONFIG_COUNT": "3",
            "GIT_CONFIG_KEY_2": f"url.{remote}.insteadOf",
            "GIT_CONFIG_VALUE_2": "https://github.com/octo/app.git",
        }

    monkeypatch.setattr(publish, "push_environment", local_push)
    return orchestrator, remote, worktree, calls, pulls


async def test_publish_commits_pushes_and_opens_one_pull_request(setup):
    orchestrator, remote, worktree, calls, pulls = setup
    run = await publish.publish_pull_request(orchestrator, "run1")
    assert run["pull_request"]["url"] == "https://github.com/octo/app/pull/12"
    assert run["pull_request"]["base"] == "dev"
    assert pulls[0]["head"] == "dark-factory/ns/key-1" and pulls[0]["base"] == "dev"
    assert pulls[0]["title"] == "Add greet"
    assert pulls[0]["body"].startswith("Closes #4\n\nAdded greet() with tests.")
    pushed = git(remote, "log", "--format=%s|%an", "dark-factory/ns/key-1", "-1").strip()
    assert pushed == "Add greet (#4)|Ada"
    assert "greet.py" in git(remote, "show", "--name-only", "--format=", "dark-factory/ns/key-1")
    assert orchestrator.store.get("issues", "gh:x:77:4")["status"] == "reviewed"
    assert orchestrator.events[-1]["event"] == "pull_request_published"
    assert "write-token" not in json.dumps(orchestrator.store.get("runs", "run1"))
    assert run["artifacts"]["head_sha"] == run["pull_request"]["head_sha"]
    assert not (await worktrees.refresh_artifacts(orchestrator, "run1"))["changed"]
    assert orchestrator.store.get("issues", "gh:x:77:4")["status"] == "reviewed"

    # A correction then republishing updates the same branch and pull request.
    (worktree / "greet.py").write_text("def greet(name):\n    return f'Hi {name}'\n")
    with pytest.raises(FactoryError) as stale:
        await publish.publish_pull_request(orchestrator, "run1")
    assert stale.value.code == "worktree_outdated"
    await worktrees.refresh_artifacts(orchestrator, "run1")
    assert orchestrator.store.get("issues", "gh:x:77:4")["status"] == "awaiting_review"
    run = await publish.publish_pull_request(orchestrator, "run1")
    assert run["pull_request"]["number"] == 12 and len(pulls) == 1
    assert git(remote, "rev-list", "--count", "dev..dark-factory/ns/key-1").strip() == "2"


async def test_publish_refuses_without_changes_or_in_wrong_state(setup):
    orchestrator, remote, worktree, calls, pulls = setup
    (worktree / "greet.py").unlink()
    with pytest.raises(FactoryError) as stale:
        await publish.publish_pull_request(orchestrator, "run1")
    assert stale.value.code == "worktree_outdated" and not calls
    assert not git(worktree, "status", "--porcelain")
    await worktrees.refresh_artifacts(orchestrator, "run1")
    with pytest.raises(FactoryError) as error:
        await publish.publish_pull_request(orchestrator, "run1")
    assert error.value.code == "nothing_to_publish" and not calls

    item = orchestrator.store.get("issues", "gh:x:77:4")
    item["status"] = "running"
    orchestrator.store.put("issues", item["id"], item)
    with pytest.raises(FactoryError) as error:
        await publish.publish_pull_request(orchestrator, "run1")
    assert error.value.code == "not_publishable"


async def test_push_refusal_is_explained_without_leaking_the_token(setup, monkeypatch):
    orchestrator, remote, worktree, calls, pulls = setup
    monkeypatch.setattr(
        publish,
        "push_environment",
        lambda url, token: {**publish.local_environment(), "GIT_TERMINAL_PROMPT": "0"},
    )

    async def refused(path, *args, env=None, secret=""):
        if args[0] == "push":
            raise publish.GitFailure("push", f"remote: Permission denied (token {secret}) 403")
        return await real(path, *args, env=env, secret=secret)

    real = publish.run_git
    monkeypatch.setattr(publish, "run_git", refused)
    with pytest.raises(FactoryError) as error:
        await publish.publish_pull_request(orchestrator, "run1")
    assert "Contents read and write" in error.value.message
    assert "write-token" not in error.value.message
    assert not pulls


def test_remote_branch_from_base_ref():
    assert publish.remote_branch("dev", "main") == "dev"
    assert publish.remote_branch("origin/dev", "main") == "dev"
    assert publish.remote_branch("refs/heads/dev", "main") == "dev"
    assert publish.remote_branch("HEAD", "main") == "main"
    assert publish.remote_branch("682e7ff", "main") == "main"


def test_push_environment_requires_https():
    with pytest.raises(FactoryError):
        publish.push_environment("git@github.com:octo/app.git", "t")
    env = publish.push_environment("https://github.com/octo/app.git", "t")
    assert env["GIT_CONFIG_KEY_1"] == "credential.helper" and env["GIT_CONFIG_VALUE_1"] == ""
    assert "t" not in [v for k, v in env.items() if not k.startswith("GIT_CONFIG_VALUE")]
