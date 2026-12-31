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
    assert client.get("/api/v1/workflow-prompts").json() == {"app": workflow.body}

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
    settings["sources"][0]["source_config"] = str(repo / "missing.md")
    assert client.put("/api/v1/settings", json=settings).status_code == 200
    source = client.get("/api/v1/state").json()["sources"][0]
    assert source["error"] and source["kind"] is None
    assert source["repository"] == str(repo.resolve())


def test_replacing_token_invalidates_cached_tracker(client, repo):
    engine = client.app.state.orchestrator
    engine.tracker_factory = lambda config: build_tracker(
        config, engine.secrets, transport=httpx.MockTransport(gh_handler)
    )
    assert client.post("/api/v1/sources", json=draft(repo, token="old-token")).status_code == 200
    original = engine.sources["app"]["adapter"]
    for name in ("other", "github-personal"):
        result = client.post("/api/v1/secrets", json={"name": name, "value": "test-token-not-for-production"})
        assert result.status_code == 204
        client.portal.call(engine.tick)
        assert original.client.is_closed == (name == "github-personal")
    assert engine.sources["app"]["error"] is None
    assert client.get("/api/v1/issues").json()[0]["issue"]["title"] == "Implement task"


def test_custom_profile_reused_and_unknown_profile_rejected_before_writes(client, repo, tmp_path):
    settings = client.get("/api/v1/settings").json()
    settings["profiles"].append({"id": "codex", "command": ["custom-acp", "--flag"]})
    saved = client.put("/api/v1/settings", json=settings).json()
    for endpoint in ("/api/v1/sources/check", "/api/v1/sources"):
        result = client.post(endpoint, json=draft(repo, agent="absent"))
        assert result.json()["error"]["code"] == "profile_not_found"
        assert not (tmp_path / "data/workflows/app.md").exists()
        assert client.app.state.orchestrator.secrets.values == {}
    data = draft(repo, agent="codex")
    assert client.post("/api/v1/sources/check", json=data).status_code == 200
    created = client.post("/api/v1/sources", json=data).json()
    assert created["sources"][0]["profile"] == "codex"
    assert created["profiles"] == saved["profiles"]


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


def test_source_color_persists_validates_and_is_backward_compatible(client, repo):
    # Legacy source without color stays valid and exposes color=None.
    created = client.post("/api/v1/sources", json=draft(repo, id="legacy"))
    assert created.status_code == 200, created.text
    assert created.json()["sources"][0]["color"] is None

    # Creating a source with uppercase #RRGGBB normalizes and exposes it on every source endpoint.
    colored = client.post("/api/v1/sources", json=draft(repo, id="colored", color="#2563EB"))
    assert colored.status_code == 200, colored.text
    colored_source = next(s for s in colored.json()["sources"] if s["id"] == "colored")
    assert colored_source["color"] == "#2563eb"

    state_sources = {s["id"]: s for s in client.get("/api/v1/state").json()["sources"]}
    assert state_sources["legacy"]["color"] is None
    assert state_sources["colored"]["color"] == "#2563eb"

    listed_sources = {s["id"]: s for s in client.get("/api/v1/sources").json()}
    assert listed_sources["legacy"]["color"] is None
    assert listed_sources["colored"]["color"] == "#2563eb"

    # PATCH /sources/{id} updates color immediately and supports clearing back to None.
    patched = client.patch("/api/v1/sources/legacy", json={"color": "#059669"})
    assert patched.status_code == 200, patched.text
    assert next(s for s in patched.json()["sources"] if s["id"] == "legacy")["color"] == "#059669"
    assert (
        next(s for s in client.get("/api/v1/state").json()["sources"] if s["id"] == "legacy")["color"]
        == "#059669"
    )

    cleared = client.patch("/api/v1/sources/legacy", json={"color": None})
    assert cleared.status_code == 200
    assert next(s for s in cleared.json()["sources"] if s["id"] == "legacy")["color"] is None

    missing = client.patch("/api/v1/sources/nope", json={"color": "#059669"})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "source_not_found"


@pytest.mark.parametrize("bad_color", ["red", "#123", "2563eb", "#gggggg", "#1234567", 123456])
def test_invalid_source_color_returns_400_on_create_and_edit(client, repo, bad_color):
    assert client.post("/api/v1/sources", json=draft(repo, id="ok")).status_code == 200

    check = client.post("/api/v1/sources/check", json=draft(repo, id="bad", color=bad_color))
    assert check.status_code == 400 and check.json()["error"]["code"] == "invalid_color"

    create = client.post("/api/v1/sources", json=draft(repo, id="bad", color=bad_color))
    assert create.status_code == 400 and create.json()["error"]["code"] == "invalid_color"

    patch = client.patch("/api/v1/sources/ok", json={"color": bad_color})
    assert patch.status_code == 400 and patch.json()["error"]["code"] == "invalid_color"

    settings = client.get("/api/v1/settings").json()
    settings["sources"][0]["color"] = bad_color
    put_settings = client.put("/api/v1/settings", json=settings)
    assert put_settings.status_code == 400 and put_settings.json()["error"]["code"] == "invalid_color"


def test_legacy_stored_settings_without_color_load_cleanly(tmp_path):
    from dark_factory.store import Store

    store = Store(tmp_path / "legacy-data")
    store.db.execute(
        "INSERT OR REPLACE INTO metadata VALUES ('settings', ?)",
        (
            '{"execution_mode":"local","sources":[{"id":"old","workflow":"/w/a.md","repository":"/r/a"}],"profiles":[]}',
        ),
    )
    store.db.commit()
    loaded = store.settings()
    assert len(loaded.sources) == 1
    assert loaded.sources[0].id == "old" and loaded.sources[0].color is None
    assert loaded.sources[0].source_config == "/w/a.md"
    store.save_settings(loaded)
    saved = store.db.execute("SELECT value FROM metadata WHERE key='settings'").fetchone()[0]
    assert '"source_config":"/w/a.md"' in saved and '"workflow":' not in saved
    assert store.settings() == loaded
    store.close()


def test_issues_endpoint_supports_source_id_filter(client):
    store = client.app.state.orchestrator.store
    store.put(
        "issues", "i1", {"id": "i1", "source_id": "alpha", "visible": True, "issue": {"identifier": "A-1"}}
    )
    store.put(
        "issues",
        "i2",
        {
            "id": "i2",
            "source_id": "beta",
            "source_ids": ["alpha", "beta"],
            "visible": True,
            "issue": {"identifier": "B-1"},
        },
    )
    store.put(
        "issues", "i3", {"id": "i3", "source_id": "gamma", "visible": True, "issue": {"identifier": "G-1"}}
    )
    store.put(
        "issues",
        "i4",
        {"id": "i4", "source_id": "alpha", "visible": False, "issue": {"identifier": "A-hidden"}},
    )

    all_ids = {item["id"] for item in client.get("/api/v1/issues").json()}
    assert all_ids == {"i1", "i2", "i3"}

    alpha_ids = {item["id"] for item in client.get("/api/v1/issues?source_id=alpha").json()}
    assert alpha_ids == {"i1", "i2"}

    beta_ids = {item["id"] for item in client.get("/api/v1/issues?source_id=beta").json()}
    assert beta_ids == {"i2"}

    repeated_ids = {item["id"] for item in client.get("/api/v1/issues?source_id=beta&source_id=gamma").json()}
    assert repeated_ids == {"i2", "i3"}

    csv_ids = {item["id"] for item in client.get("/api/v1/issues?source_id=alpha,gamma").json()}
    assert csv_ids == {"i1", "i2", "i3"}

    assert client.get("/api/v1/issues?source_id=unknown").json() == []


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


def test_create_source_with_default_workflow(client, repo):
    payload = draft(repo, default_workflow="checks")
    for path in ("/api/v1/sources/check", "/api/v1/sources"):
        assert client.post(path, json=payload).status_code == 404
    settings = client.get("/api/v1/settings").json()
    assert not settings["sources"]
    settings["workflows_yaml"] = "id: checks\nsteps:\n  status: {type: command, command: [git, status]}"
    assert client.put("/api/v1/settings", json=settings).status_code == 200
    created = client.post("/api/v1/sources", json=payload)
    assert created.status_code == 200, created.text
    assert client.get("/api/v1/settings").json()["sources"][0]["default_workflow"] == "checks"
    assert client.get("/api/v1/state").json()["sources"][0]["default_workflow"] == "checks"
