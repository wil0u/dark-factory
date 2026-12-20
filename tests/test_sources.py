import subprocess

import httpx
import pytest
from conftest import response
from fastapi.testclient import TestClient
from test_trackers import gh_handler

from dark_factory import sources
from dark_factory.api import create_app
from dark_factory.config import Workflow
from dark_factory.domain import FactoryError
from dark_factory.trackers import build_tracker

TOKEN = "local-test-session"


class Vault:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def resolve(self, reference):
        value = self.values.get(reference.removeprefix("keyring:"))
        if not value:
            raise FactoryError("missing_secret", f"Secret reference is not configured: {reference}")
        return value

    def save(self, name, value):
        self.values[name] = value

    def exists(self, name):
        return bool(self.values.get(name))

    def redact(self, text, values):
        return text


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "app"
    path.mkdir()
    git = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q", "-b", "dev"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    def fake(config, secrets, **kwargs):
        return build_tracker(config, secrets, transport=httpx.MockTransport(gh_handler))

    monkeypatch.setattr(sources, "build_tracker", fake)
    with TestClient(
        create_app(tmp_path / "data", token=TOKEN, start_loop=False),
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as value:
        value.app.state.orchestrator.secrets = Vault()
        yield value


def draft(repo, **changes):
    return {
        "id": "app",
        "kind": "github",
        "repository": str(repo),
        "base_ref": "dev",
        "token_name": "github-personal",
        "token": "test-token-not-for-production",
        "provider": {"repository": "https://github.com/octo/app"},
        **changes,
    }


def test_check_uses_the_typed_token_without_saving_it(client, repo):
    result = client.post("/api/v1/sources/check", json=draft(repo))
    assert result.status_code == 200, result.text
    assert result.json() == {
        "user": {"id": "9", "name": "ada"},
        "boards": [{"id": "77", "name": "octo/app (issues)"}],
        "issues": 1,
        "dispatchable": 1,
    }
    assert client.app.state.orchestrator.secrets.values == {}


def test_create_writes_workflow_saves_token_and_adds_claude_profile(client, repo, tmp_path):
    result = client.post("/api/v1/sources", json=draft(repo, active_filter=[" ready ", ""]))
    assert result.status_code == 200, result.text
    settings = result.json()
    source = settings["sources"][0]
    assert source["repository"] == str(repo.resolve()) and source["profile"] == "claude"
    assert source["base_ref"] == "dev"
    assert {"id": "claude", "command": ["claude-agent-acp"]}.items() <= settings["profiles"][-1].items()
    assert client.app.state.orchestrator.secrets.values == {
        "github-personal": "test-token-not-for-production"
    }

    workflow = Workflow(tmp_path / "data" / "workflows" / "app.md")
    tracker = workflow.config.tracker
    assert tracker.kind == "github" and tracker.active_states == ["open"]
    assert tracker.provider == {
        "repository": "octo/app",
        "token_ref": "keyring:github-personal",
        "active_labels": ["ready"],
    }
    assert "test-token" not in workflow.path.read_text()
    assert workflow.config.agent.handoff == "local_review"

    state = client.get("/api/v1/state").json()["sources"]
    assert state[0]["repository"] == str(repo.resolve())
    assert [(x["id"], x["kind"], x["remote"], x["secret"]) for x in state] == [
        ("app", "github", "octo/app", "keyring:github-personal")
    ]
    assert "test-token" not in str(state)
    secrets = client.get("/api/v1/secrets").json()
    assert secrets == [{"name": "github-personal", "exists": True, "sources": ["app"]}]
    assert "test-token" not in str(secrets)

    again = client.post("/api/v1/sources", json=draft(repo))
    assert again.status_code == 400 and again.json()["error"]["code"] == "source_exists"


def test_state_keeps_local_repository_when_workflow_cannot_load(client, repo):
    settings = client.post("/api/v1/sources", json=draft(repo)).json()
    settings["sources"][0]["workflow"] = str(repo / "missing.md")
    assert client.put("/api/v1/settings", json=settings).status_code == 200
    source = client.get("/api/v1/state").json()["sources"][0]
    assert source["error"] and source["kind"] is None
    assert source["repository"] == str(repo.resolve())


def test_create_adds_antigravity_profile_when_selected(client, repo):
    result = client.post("/api/v1/sources", json=draft(repo, agent="antigravity"))
    assert result.status_code == 200, result.text
    settings = result.json()
    assert settings["sources"][0]["profile"] == "antigravity"
    assert {"id": "antigravity", "command": ["agy", "acp"]}.items() <= settings["profiles"][-1].items()


def test_create_rejects_bad_repository_branch_or_missing_token(client, repo, tmp_path):
    missing = client.post("/api/v1/sources", json=draft(tmp_path / "nope"))
    assert missing.json()["error"]["code"] == "repository_not_found"
    branch = client.post("/api/v1/sources", json=draft(repo, base_ref="main"))
    assert branch.json()["error"]["code"] == "invalid_repository"
    case = client.post("/api/v1/sources", json=draft(repo, base_ref="Dev"))
    # Resolved or not by the file system, the wrong case is refused with the right name.
    assert case.json()["error"]["code"] in {"invalid_base_ref", "invalid_repository"}
    if case.json()["error"]["code"] == "invalid_base_ref":
        assert "'dev'" in case.json()["error"]["message"]
    token = client.post("/api/v1/sources", json=draft(repo, token=""))
    assert token.json()["error"]["code"] == "missing_secret"
    assert client.get("/api/v1/settings").json()["sources"] == []
    assert not (tmp_path / "data" / "workflows" / "app.md").exists()


def test_create_reuses_a_saved_token_and_requires_azure_states(client, repo):
    client.app.state.orchestrator.secrets.save("github-personal", "saved")
    assert client.post("/api/v1/sources", json=draft(repo, token=None)).status_code == 200

    azure = draft(
        repo,
        id="ado",
        kind="azure_devops",
        provider={"url": "https://dev.azure.com/o", "project": "P", "team": "T", "board_id": "b"},
    )
    result = client.post("/api/v1/sources/check", json=azure)
    assert result.json()["error"]["code"] == "tracker_config_error"
    assert "backlog_id" in result.json()["error"]["message"]
    azure["provider"]["backlog_id"] = "Microsoft.RequirementCategory"
    result = client.post("/api/v1/sources/check", json=azure)
    assert "states" in result.json()["error"]["message"]


def test_github_repository_accepts_pasted_urls():
    for value in ["octo/app", "https://github.com/octo/app.git", "git@github.com:octo/app.git", "octo/app/"]:
        assert sources.github_repository(value) == "octo/app"


def test_check_reports_provider_errors(client, repo, monkeypatch):
    def denied(config, secrets, **kwargs):
        return build_tracker(config, secrets, transport=httpx.MockTransport(lambda r: response(r, {}, 401)))

    monkeypatch.setattr(sources, "build_tracker", denied)
    result = client.post("/api/v1/sources/check", json=draft(repo))
    assert result.json()["error"]["code"] == "tracker_auth_error"


def test_secret_names_are_listed_without_values(client):
    assert client.get("/api/v1/secrets").json() == []
    assert client.post("/api/v1/secrets", json={"name": "github-app", "value": "v"}).status_code == 204
    assert client.get("/api/v1/secrets").json() == [{"name": "github-app", "exists": True, "sources": []}]
    assert client.get("/api/v1/secrets/github-app").json() == {"name": "github-app", "exists": True}
    assert client.get("/api/v1/secrets/other").json() == {"name": "other", "exists": False}
    assert client.get("/api/v1/secrets/bad name").json()["error"]["code"] == "invalid_secret"


def test_base_ref_case_is_checked_against_existing_refs(repo):
    import shutil

    git = shutil.which("git")
    sources.verify_ref_case(git, repo, "dev")
    sources.verify_ref_case(git, repo, "HEAD")
    sources.verify_ref_case(git, repo, "refs/heads/dev")
    with pytest.raises(FactoryError) as error:
        sources.verify_ref_case(git, repo, "Dev")
    assert error.value.code == "invalid_base_ref" and "'dev'" in error.value.message


def test_create_source_persists_and_exposes_auto_approve_labels(client, repo):
    bad = client.post("/api/v1/sources", json=draft(repo, auto_approve_labels=["agent-*"]))
    assert bad.status_code == 422

    created = client.post(
        "/api/v1/sources", json=draft(repo, auto_approve_labels=[" Agent-Ready ", "auto-fix", ""])
    )
    assert created.status_code == 200, created.text
    settings = client.get("/api/v1/settings").json()
    assert settings["sources"][0]["auto_approve_labels"] == ["agent-ready", "auto-fix"]
    state = client.get("/api/v1/state").json()
    assert state["sources"][0]["auto_approve_labels"] == ["agent-ready", "auto-fix"]
