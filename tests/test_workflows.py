import asyncio
import json

import pytest
from test_local import native_engine
from test_orchestrator import WaitingSession, setup

from dark_factory import sessions
from dark_factory.domain import AgentProfile, AutoLaunchRule, FactoryError, Settings
from dark_factory.orchestrator import safe_error
from dark_factory.workflow_engine import EXECUTORS, execute_workflow


@pytest.mark.parametrize(
    "steps",
    [
        "a: {type: python, function: eval}",
        "a: {type: python, function: run_tests, inherit_prompt: false}",
        "a: {type: approval, title: Title, prompt: Read, inherit_prompt: true}",
        "a: {type: command, command: [ls], inherit_prompt: true}",
        "a: {type: acp, profile: unknown, prompt: hi}",
        "a: {type: command, command: []}",
        "a: {type: command, command: [ls], function: run_tests}",
        "a: {type: command, command: [ls], depends_on: [missing]}",
        "a: {type: command, command: [ls], depends_on: [b]}\n  b: {type: command, command: [ls], depends_on: [a]}",
        "a: {type: acp, profile: dcode, prompt: '{{ results.b }}'}",
        "a: {type: acp, profile: dcode, prompt: '{{ results[key] }}'}",
        "a: {type: command, command: [ls], when: results.x}",
        "a: {type: command, command: [ls], outputs: {x: code}}",
        "a: {type: command, command: [ls]}\n  a: {type: command, command: [ls]}",
    ],
)
def test_bad_definition(steps):
    with pytest.raises(FactoryError):
        Settings(workflows_yaml="id: demo\nsteps:\n  " + steps).workflows


FLOW = """
id: development
steps:
  review:
    type: acp
    profile: second
    depends_on: [security]
    prompt: "Files {{ results.plan.files | json }} / {{ results.security }}"
  plan:
    type: acp
    profile: dcode
    prompt: "Plan {{ ticket.title }}"
    outputs:
      files: list[string]
      required: boolean
  security:
    type: acp
    profile: second
    depends_on: [plan]
    when: results.plan.required
    prompt: "Review"
"""


@pytest.mark.parametrize(
    "response", ["bad json", '{"files":[],"required":"false"}', '{"files":[1],"required":true}']
)
async def test_invalid_output_kept_and_successors_blocked(response):
    flow = Settings(workflows_yaml=FLOW, profiles=[AgentProfile(), AgentProfile(id="second")]).workflows[
        "development"
    ]
    records = {}

    async def acp(profile, prompt, step):
        return response

    async def save(step):
        records[step.step_id] = step.model_dump()

    with pytest.raises(FactoryError) as error:
        await execute_workflow(
            flow, dict(acp=acp, error=safe_error, ticket={"title": "test"}, results={}, steps={}), save
        )
    assert error.value.code == "invalid_output"
    assert records["plan"]["raw_output"] == response
    assert [r["status"] for r in records.values()] == ["failed", "blocked", "blocked"]


async def test_business_failure_and_conditions(monkeypatch):
    flow = Settings(
        workflows_yaml="""
id: checks
steps:
  tests: {type: python, function: run_tests}
  next: {type: command, command: [ls], depends_on: [tests], when: results.tests.passed}
  final: {type: command, command: [ls], depends_on: [next], when: results.tests.missing}
"""
    ).workflows["checks"]

    async def negative(node, ctx, step):
        return {"passed": False}

    async def save(step):
        pass

    monkeypatch.setitem(EXECUTORS, "python", negative)
    ctx = dict(error=safe_error, steps={}, results={})
    with pytest.raises(FactoryError, match="results.tests.missing"):
        await execute_workflow(flow, ctx, save)
    assert ctx["steps"] == {"tests": "completed", "next": "skipped", "final": "failed"}
    assert ctx["results"]["next"] is None


@pytest.mark.parametrize("inherit", [False, True])
async def test_tag_workflow_sessions_and_tokens(tmp_path, inherit):
    closed = []

    class Session(WaitingSession):
        def __init__(self, backend, name, profile, config, emit, **kwargs):
            self.emit, self.profile = emit, profile

        async def start(self):
            await self.emit({"event": "session_started", "session_id": "session-" + self.profile.id})

        async def turn(self, prompt):
            await self.emit({"event": "turn_completed", "usage": {"total_tokens": 5}})
            if self.profile.id == "dcode":
                assert "JSON Schema" in prompt
                return '{"files":["é.py"],"required":false}'
            return prompt

        async def close(self):
            closed.append(self.profile.id)

    store, engine = await setup(tmp_path, Session)
    try:
        settings = engine.settings.model_copy(deep=True)
        settings.workflows_yaml = FLOW
        settings.profiles.append(AgentProfile(id="second"))
        settings.sources[0].default_workflow = "development" if inherit else None
        settings.sources[0].auto_launch_rules = [
            AutoLaunchRule(tag="go", profile=None if inherit else "workflow:development")
        ]
        await engine.save_settings(settings)
        engine.sources["demo"]["adapter"].issues[0].labels = ["demo", "go"]
        await engine.tick(force=True)
        await asyncio.gather(*engine.running.values())
        run = store.run_with_events(store.get("issues", "demo:1")["run_id"])
        assert run["status"] == "awaiting_review", run["error"]
        assert run["trigger"] == "auto"
        assert run["tokens"]["total_tokens"] == 10
        assert run["final_message"] == 'Files ["é.py"] / '
        assert closed == ["dcode", "second"]
        assert [s["status"] for s in run["steps"]] == ["completed", "skipped", "completed"]
        assert run["steps"][0]["tokens"]["total_tokens"] == 5
        assert [s["step_id"] for s in sessions.list_sessions(engine, "demo:1")] == ["plan", "review"]
        assert await sessions.prepare(engine, run["id"], "acp_id", "review") == {
            "session_id": "session-second"
        }
        assert not engine.backend.names
    finally:
        await engine.close()
        store.close()


async def test_native_mixed_workflow(tmp_path):
    store, engine = await native_engine(tmp_path)
    try:
        engine.settings.profiles.append(engine.settings.profiles[0].model_copy(update={"id": "second"}))
        engine.settings.workflows_yaml = """
id: build
steps:
  start: {type: acp, profile: dcode, prompt: Start}
  files: {type: command, command: [git, status, --short], depends_on: [start]}
  tests: {type: python, function: run_tests, depends_on: [files]}
  review: {type: acp, profile: second, prompt: '{{ results.tests | json }}', depends_on: [tests]}
"""
        run = await engine.decide("demo:1", "approve", workflow_id="build")
        await engine.tick()
        await asyncio.wait_for(asyncio.gather(*engine.running.values()), 30)
        current = store.run_with_events(run["id"])
        assert current["status"] == "awaiting_review", current["error"]
        first, files, tests, last = current["steps"]
        assert first["session_id"] and last["session_id"]
        assert "result.txt" in files["raw_output"]
        assert tests["result"]["passed"]
        assert json.loads(last["prompt"]) == tests["result"]
        assert len(current["validations"]) == 1
        assert not engine.backend.names
    finally:
        await engine.close()
        store.close()


async def test_stale_approval_and_cancel(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        engine.settings.profiles.append(AgentProfile(id="second"))
        engine.settings.workflows_yaml = FLOW
        run = await engine.decide("demo:1", "approve", workflow_id="development")
        engine.settings.profiles[-1].command = ["changed"]
        await engine.tick()
        assert store.get("runs", run["id"])["status"] == "stale"
        run = await engine.decide("demo:1", "approve", workflow_id="development")
        await engine.tick()
        async with asyncio.timeout(5):
            while not any(s["session_id"] for s in store.steps(run["id"])):
                await asyncio.sleep(0.01)
        await engine.decide("demo:1", "cancel")
        await asyncio.gather(*engine.running.values())
        assert [s["status"] for s in store.steps(run["id"])] == ["interrupted", "blocked", "blocked"]
        assert not engine.backend.names
    finally:
        await engine.close()
        store.close()


async def test_secrets_and_profile_environments(tmp_path, monkeypatch):
    store, engine = await native_engine(tmp_path)
    token = 'secret-"value'
    monkeypatch.setenv("DF_TEST_SECRET", token)
    environments = []

    class FakeSession(WaitingSession):
        def __init__(self, backend, name, profile, config, emit, **kwargs):
            self.emit = emit
            environments.append(backend.names[name]["env"].get("DF_PRIVATE"))

        async def turn(self, prompt):
            await self.emit({"event": "text", "data": token})
            return json.dumps({"value": token})

    try:
        engine.session_factory = FakeSession
        engine.settings.profiles[0].secret_env = {"DF_PRIVATE": "$DF_TEST_SECRET"}
        engine.settings.profiles.append(AgentProfile(id="second"))
        engine.settings.workflows_yaml = """
id: environments
steps:
  first:
    type: acp
    profile: dcode
    prompt: "Start"
    outputs: {value: string}
  last: {type: acp, profile: second, depends_on: [first], prompt: '{{ results.first | json }}'}
"""
        run = await engine.decide("demo:1", "approve", workflow_id="environments")
        await engine.tick()
        await asyncio.gather(*engine.running.values())
        current = store.run_with_events(run["id"])
        assert current["status"] == "awaiting_review", current["error"]
        assert environments == [token, None]
        assert "secret-" not in json.dumps(current)
        assert current["steps"][0]["result"]["value"] == "[REDACTED]"
    finally:
        await engine.close()
        store.close()


async def test_failed_command_releases_terminal_and_keeps_log(tmp_path):
    store, engine = await native_engine(tmp_path)
    try:
        engine.settings.workflows_yaml = """
id: failure
steps:
  failed: {type: command, command: [git, rev-parse, --verify, refs/heads/not-present]}
  next: {type: python, function: get_git_diff, depends_on: [failed]}
"""
        run = await engine.decide("demo:1", "approve", workflow_id="failure")
        await engine.tick()
        await asyncio.gather(*engine.running.values())
        current = store.run_with_events(run["id"])
        assert current["status"] == "failed"
        failed, blocked = current["steps"]
        assert failed["logs"][0]["exit_code"] != 0
        assert failed["raw_output"] and failed["error"] and failed["duration"]
        assert blocked["status"] == "blocked"
        assert not engine.backend.names
    finally:
        await engine.close()
        store.close()


def test_workflow_configuration_and_decision_api(tmp_path):
    from fastapi.testclient import TestClient
    from test_demo_api import wait_for

    from dark_factory.api import create_app

    app = create_app(tmp_path, demo=True, token="workflows")
    with TestClient(app, headers={"Authorization": "Bearer workflows"}) as client:
        settings = client.get("/api/v1/settings").json()
        settings["workflows_yaml"] = FLOW
        assert client.put("/api/v1/settings", json=settings).status_code == 400
        settings["workflows_yaml"] = """
id: example
steps:
  first: {type: acp, profile: dcode, prompt: '{{ ticket.title }}'}
---
id: other
steps:
  next: {type: acp, profile: dcode, prompt: 'Other'}
"""
        assert client.put("/api/v1/settings", json=settings).status_code == 200
        assert client.get("/api/v1/state").json()["workflows"] == ["example", "other"]
        wait_for(client, lambda: client.get("/api/v1/issues").json())
        response = client.post(
            "/api/v1/issues/demo:1/decision", json={"action": "approve", "workflow_id": "example"}
        )
        assert response.status_code == 200, response.text
        path = "/api/v1/runs/" + response.json()["id"]
        run = wait_for(
            client,
            lambda: (
                value
                if (value := client.get(path).json())["status"] in {"failed", "awaiting_review"}
                else None
            ),
        )
        assert run["status"] == "awaiting_review", run["error"]
        (step,) = run["steps"]
        assert step["raw_output"] == step["result"] == run["final_message"]
        assert client.post(
            path + "/resume-session", json={"target": "acp_id", "step_id": "first"}
        ).json() == {"session_id": step["session_id"]}


async def test_skill_cache_and_stale_content(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        folder = tmp_path / "guide"
        folder.mkdir()
        file = folder / "SKILL.md"
        file.write_text("v1")
        settings = engine.settings
        settings.skills = {"guide": str(folder)}
        settings.workflows_yaml = (
            "id: x\nsteps:\n  a: {type: acp, profile: dcode, prompt: hi, skills: [guide]}"
        )
        run = await engine.decide("demo:1", "approve", workflow_id="x")
        file.write_text("v2")
        await engine.tick()
        assert store.get("runs", run["id"])["status"] == "stale"
        (folder / "bad").symlink_to(tmp_path)
        with pytest.raises(FactoryError):
            settings.validate_skills()
        settings.skills = {}
        with pytest.raises(FactoryError):
            _ = settings.workflows
        settings.workflows_yaml = "id: x\nsteps:\n  a: {type: command, command: [ls], skills: []}"
        with pytest.raises(FactoryError):
            _ = settings.workflows
    finally:
        await engine.close()
        store.close()


async def test_documents_frozen_before_next_step_and_refresh(tmp_path):
    import base64
    from pathlib import Path

    from dark_factory import documents, worktrees

    store, engine = await native_engine(tmp_path)
    try:
        engine.settings.workflows_yaml = """
id: docs
steps:
  create:
    type: acp
    profile: dcode
    prompt: Write
    artifacts: [{path: result.txt}, {path: missing.txt}]
  delete:
    type: command
    depends_on: [create]
    command: [git, clean, -f, result.txt]
"""
        run = await engine.decide("demo:1", "approve", workflow_id="docs")
        await engine.tick()
        await asyncio.gather(*engine.running.values())
        current = store.run_with_events(run["id"])
        first, last = current["steps"]
        assert first["status"] == last["status"] == "completed"
        doc, missing = first["artifacts"]
        assert missing["error"]
        path = Path(current["workspace"]["path"]) / "result.txt"
        assert not path.exists()
        path.write_text("changed")
        await worktrees.refresh_artifacts(engine, run["id"])
        path.unlink()
        await engine.backend.cleanup(run["workspace_key"])
        _, files = documents.read(store, run["id"], doc["id"])
        assert base64.b64decode(files["result.txt"]).decode() == first["result"]
    finally:
        await engine.close()
        store.close()


@pytest.mark.parametrize(
    "path",
    ["/etc/passwd", "../x", "%2e%2e/x", "C:/file", "a\\b", ".git/config", ".env", "id_rsa", "a/secrets.json"],
)
def test_document_paths(path):
    from dark_factory.workflow_models import ArtifactDefinition

    with pytest.raises(ValueError):
        ArtifactDefinition(path=path)


@pytest.mark.parametrize(
    "fields",
    [
        "artifacts_from: [other]",
        "skills: []",
        "outputs: {}",
        "command: [ls]",
        "profile: dcode",
        "artifacts: []",
    ],
)
def test_approval_parameters(fields):
    with pytest.raises(FactoryError):
        _ = Settings(
            workflows_yaml="id: x\nsteps:\n  other: {type: command, command: [ls]}\n  a: {type: approval, title: test, prompt: hi, "
            + fields
            + "}"
        ).workflows


@pytest.mark.parametrize("action", ["reject", "cancel", "stale", "approve"])
async def test_approval_guards_successor(tmp_path, action):
    from pathlib import Path

    from test_orchestrator import settled, waiting

    store, engine = await native_engine(tmp_path)
    try:
        engine.settings.workflows_yaml = """
id: x
steps:
  read: {type: command, command: [git, status], artifacts: [{path: README.md}]}
  gate: {type: approval, title: Test, prompt: '{{ results.read.output }}', depends_on: [read], artifacts_from: [read]}
  next: {type: command, command: [git, status], depends_on: [gate]}
"""
        run = await engine.decide("demo:1", "approve", workflow_id="x")
        await engine.tick()
        key = await waiting(engine, run, "gate")
        first, gate, last = store.steps(run["id"])
        assert last["status"] == "pending" and gate["artifacts"][0]["id"] == first["artifacts"][0]["id"]
        with pytest.raises(FactoryError):
            await engine.decide_step(*key, "reject", " ")
        if action == "stale":
            Path(store.get("runs", run["id"])["workspace"]["path"], "new").write_text("change")
            with pytest.raises(FactoryError):
                await engine.decide_step(*key, "approve")
        else:
            await engine.decide_step(*key, action, "comment")
        with pytest.raises(FactoryError):
            await engine.decide_step(*key, "approve")
        await settled(engine)
        current = store.run_with_events(run["id"])
        assert current["steps"][2]["status"] == ("completed" if action == "approve" else "blocked")
        if action == "stale":
            assert current["error"]["code"] == "approval_stale"
        else:
            assert current["steps"][1]["decision"]["comment"] == "comment"
        assert current["status"] == {"cancel": "interrupted", "approve": "awaiting_review"}.get(
            action, "failed"
        )
        assert not engine.paused and not engine.approvals
    finally:
        await engine.close()
        store.close()


async def test_profile_and_workflow_share_skills_with_frozen_approval(tmp_path):
    from pathlib import Path

    from test_orchestrator import settled, waiting

    from dark_factory import documents

    store, engine = await native_engine(tmp_path)
    roots = []

    class Reader(WaitingSession):
        def __init__(self, backend, name, *args, **kwargs):
            super().__init__(backend, name, *args, **kwargs)
            self.root = Path(backend.skill_root(name))
            roots.append(self.root)
            self.cwd = Path(backend.workspace_path(name))

        async def turn(self, prompt):
            chosen = sorted(p.name for p in (self.root / ".agents/skills").iterdir())
            (self.cwd / "report.md").write_text(",".join(chosen))
            return ",".join(chosen)

    try:
        engine.session_factory = Reader
        profile = engine.settings.profiles[0]
        profile.command = ["codex-acp"]
        profile.skills = ["A", "B"]
        for key in "ABC":
            folder = tmp_path / key
            folder.mkdir()
            (folder / "SKILL.md").write_text(key)
            engine.settings.skills[key] = str(folder)
        engine.settings.workflows_yaml = """
id: combined
steps:
  first: {type: acp, profile: dcode, prompt: Read, skills: [B,C], artifacts: [{path: report.md}]}
  review: {type: approval, title: Review, prompt: '{{ results.first }}', depends_on: [first], artifacts_from: [first]}
  last: {type: acp, profile: dcode, prompt: Read, depends_on: [review]}
"""
        run = await engine.decide("demo:1", "approve", workflow_id="combined")
        await engine.tick()
        key = await waiting(engine, run, "review")
        assert not roots[0].exists()
        gate = store.steps(run["id"])[1]
        assert gate["prompt"] == "A,B,C"
        await engine.decide_step(*key, "approve")
        await settled(engine)
        assert store.steps(run["id"])[2]["result"] == "A,B"
        _, files = documents.read(store, run["id"], gate["artifacts"][0]["id"])
        assert files["report.md"] == "QSxCLEM="
        direct = await engine.decide("demo:2", "approve")
        await engine.tick()
        await settled(engine)
        assert store.get("runs", direct["id"])["final_message"] == "A,B"
        assert len(set(roots)) == 3 and not any(root.exists() for root in roots)
    finally:
        await engine.close()
        store.close()


@pytest.mark.parametrize("name", ["direct", "plan-review"])
def test_optional_plan_examples(name):
    from pathlib import Path

    yaml = (Path(__file__).parents[1] / "examples" / f"{name}.yaml").read_text()
    assert name in Settings(workflows_yaml=yaml).workflows


@pytest.mark.parametrize(
    ("inherit_source", "inherit_profile", "expected"),
    [
        (False, False, ["step"]),
        (True, False, ["step"]),
        (False, True, ["profile", "step"]),
        (True, True, ["source", "profile", "step"]),
    ],
)
async def test_prompt_inheritance_in_agent_sessions(tmp_path, inherit_source, inherit_profile, expected):
    prompts = []

    class Session(WaitingSession):
        async def turn(self, prompt):
            prompts.append(prompt)
            return "OK"

    store, engine = await setup(tmp_path, Session)
    try:
        issue = engine.sources["demo"]["adapter"].issues[0]
        issue.title = "Ticket {{ untouched }}"
        workflow = engine.sources["demo"]["workflow"]
        profile = AgentProfile(id="worker", prompt="Profil {{ issue.title }}", inherit_prompt=inherit_source)
        engine.settings.profiles.append(profile)
        engine.settings.workflows_yaml = (
            """
id: dev
steps:
  code:
    type: acp
    profile: worker
    prompt: "Étape {{ ticket.title }}"
"""
            + f"    inherit_prompt: {str(inherit_profile).lower()}\n"
        )
        run = await engine.decide("demo:1", "approve", workflow_id="dev")
        await engine.tick()
        await asyncio.gather(*engine.running.values())
        parts = {
            "source": workflow.render(issue, None),
            "profile": "Profil " + issue.title,
            "step": "Étape " + issue.title,
        }
        assert prompts == ["\n\n".join(parts[key] for key in expected)]
        assert store.steps(run["id"])[0]["prompt"] == prompts[0]
    finally:
        await engine.close()
        store.close()


def test_inherit_prompt_changes_approval_only_when_enabled():
    from dark_factory.orchestrator import definition_hash

    settings = Settings(workflows_yaml="id: dev\nsteps:\n  a: {type: acp, profile: dcode, prompt: hi}")
    original = definition_hash(settings, "dev")
    settings.workflows_yaml = settings.workflows_yaml.replace("hi}", "hi, inherit_prompt: false}")
    assert definition_hash(settings, "dev") == original
    settings.workflows_yaml = settings.workflows_yaml.replace("false", "true")
    assert definition_hash(settings, "dev") != original
    before = definition_hash(settings, "dev")
    settings.profiles[0].inherit_prompt = True
    assert definition_hash(settings, "dev") != before


@pytest.mark.parametrize("override,expected", [(None, "checks"), ("", None), ("other", "other")])
async def test_source_default_workflow(tmp_path, override, expected):
    store, engine = await setup(tmp_path, WaitingSession)
    try:
        settings = engine.settings.model_copy(deep=True)
        settings.workflows_yaml = "\n---\n".join(
            f"id: {name}\nsteps:\n  status: {{type: command, command: [git, status]}}"
            for name in ("checks", "other")
        )
        source = settings.sources[0]
        source.default_workflow = "checks"
        source.auto_launch_rules = [AutoLaunchRule(tag="go"), AutoLaunchRule(tag="direct", profile="dcode")]
        assert source.resolve_launch(["go"])[0] == "workflow:checks"
        assert source.resolve_launch(["direct"])[0] == "dcode"
        await engine.save_settings(settings)
        assert engine.state()["sources"][0]["default_workflow"] == "checks"
        with pytest.raises(FactoryError, match="checks"):
            await engine.save_settings(settings.model_copy(update={"workflows_yaml": ""}))
        await engine.tick(force=True)
        run = await engine.decide("demo:1", "approve", workflow_id=override)
        assert run.get("workflow_id") == expected
    finally:
        await engine.close()
        store.close()


async def test_overlapping_sources_with_different_defaults_conflict(tmp_path):
    store, engine = await setup(tmp_path, WaitingSession)
    try:
        settings = engine.settings.model_copy(deep=True)
        settings.workflows_yaml = "id: checks\nsteps:\n  status: {type: command, command: [git, status]}"
        settings.sources.append(
            settings.sources[0].model_copy(update={"id": "other", "default_workflow": "checks"})
        )
        await engine.save_settings(settings)
        issue = engine.sources["demo"]["adapter"].issues[0]
        await engine.observe(issue, "demo")
        await engine.observe(issue, "other")
        assert store.get("issues", issue.id)["routing_conflict"]
    finally:
        await engine.close()
        store.close()
