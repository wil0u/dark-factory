import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from acp import RequestError
from acp.schema import PermissionOption, ToolCallUpdate
from fastapi.testclient import TestClient

from dark_factory.agents import ACPClient, ACPSession
from dark_factory.api import create_app
from dark_factory.config import Workflow
from dark_factory.demo import configure_demo
from dark_factory.domain import FactoryError, Issue, Settings, Source
from dark_factory.execution import process, source_sha
from dark_factory.local import LocalBackend
from dark_factory.orchestrator import Orchestrator
from dark_factory.store import Store

TOKEN = "local-test-session"
PLAN = "## Étapes\n\n1. Ajouter greet.\n2. Tester."


class RecordingSession:
    """Answers every turn with PLAN and records prompts, read-only flags and its own lifecycle."""

    prompts: list = []
    read_only: list = []
    answer = PLAN

    def __init__(self, backend, name, profile, config, emit, mcp_servers=(), *, read_only=False):
        self.emit = emit
        type(self).read_only.append(read_only)

    async def start(self):
        await self.emit({"event": "session_started", "session_id": "recording"})

    async def turn(self, prompt):
        type(self).prompts.append(prompt)
        return type(self).answer

    async def close(self):
        pass


class SlowSession(RecordingSession):
    async def turn(self, prompt):
        await asyncio.Event().wait()


@pytest.fixture(autouse=True)
def reset_recordings():
    RecordingSession.prompts, RecordingSession.read_only = [], []
    RecordingSession.answer = PLAN


async def setup(tmp_path, session=RecordingSession):
    store = Store(tmp_path)
    backend = await configure_demo(store)
    engine = Orchestrator(store, demo=True, backend=backend, session_factory=session)
    await engine.configure_sources()
    await engine.tick(force=True)
    return store, engine


async def generated(engine, plan):
    await asyncio.wait_for(asyncio.gather(*list(engine.planner.tasks.values()), return_exceptions=True), 10)
    return engine.planner.get(plan["id"])


async def test_plan_and_implementation_fetch_the_base_when_the_workspace_is_created(tmp_path, monkeypatch):
    store = Store(tmp_path / "data")
    await configure_demo(store)
    settings = store.settings()
    remote = settings.sources[0].repository
    await process(["git", "-C", remote, "branch", "-M", "main"])
    clone = tmp_path / "clone"
    await process(["git", "clone", remote, str(clone)])
    settings.sources[0].repository = str(clone)
    settings.sources[0].base_ref = "main"
    store.save_settings(settings)
    local_git = ["git", "-C", str(clone)]
    local_head = await process([*local_git, "rev-parse", "HEAD"])
    (clone / "README.md").write_text("Local staged changes\n", encoding="utf-8")
    await process([*local_git, "add", "README.md"])

    async def advance_remote():
        git = ["git", "-C", remote]
        await process(
            [
                *git,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@localhost",
                "commit",
                "--allow-empty",
                "-m",
                "Advance main",
            ]
        )
        return (await process([*git, "rev-parse", "HEAD"])).decode().strip()

    engine = Orchestrator(store, demo=True, session_factory=RecordingSession)
    prepare = engine.backend.prepare
    workspaces = []

    async def record_workspace(key, source, sha):
        workspace = await prepare(key, source, sha)
        git = ["git", "-C", workspace.path]
        workspaces.append((await process([*git, "rev-parse", "HEAD"])).decode().strip())
        return workspace

    monkeypatch.setattr(engine.backend, "prepare", record_workspace)
    try:
        await engine.configure_sources()
        await engine.tick(force=True)
        plan_head = await advance_remote()
        plan = await generated(engine, await engine.planner.generate("demo:1"))
        assert plan["status"] == "draft", plan
        await engine.planner.validate(plan["id"])
        run = await engine.decide("demo:1", "approve", plan_id=plan["id"])
        implementation_head = await advance_remote()
        await engine.tick()
        await asyncio.wait_for(asyncio.gather(*list(engine.running.values()), return_exceptions=True), 15)
        completed = store.get("runs", run["id"])
        assert completed["status"] == "awaiting_review", completed
        assert completed["base_sha"] == implementation_head
        assert workspaces == [plan_head, implementation_head]

        # A correction reuses the saved worktree even if the remote is now unreachable.
        await process([*local_git, "remote", "set-url", "origin", str(tmp_path / "missing")])
        corrected = await engine.decide("demo:1", "correct", "Refine implementation")
        await engine.tick()
        await asyncio.wait_for(asyncio.gather(*list(engine.running.values()), return_exceptions=True), 15)
        assert store.get("runs", corrected["id"])["status"] == "awaiting_review"
        assert workspaces[-1] == implementation_head
        assert await process([*local_git, "rev-parse", "HEAD"]) == local_head
        assert await process([*local_git, "show", ":README.md"]) == b"Local staged changes\n"
        with pytest.raises(FactoryError, match="Unable to fetch"):
            await source_sha(settings.sources[0].model_copy(update={"base_ref": "origin/main"}))
    finally:
        await engine.close()
        store.close()


@pytest.mark.parametrize("profile_prompt", [None, "Handle {{ issue.identifier }} via MCP."])
async def test_generate_edit_validate_and_implement_with_plan(tmp_path, profile_prompt):
    store, engine = await setup(tmp_path)
    try:
        settings = store.settings()
        settings.profiles[0].prompt = profile_prompt
        await engine.save_settings(settings)
        assert store.settings().profiles[0].prompt == profile_prompt
        expected = "Handle DEMO-1 via MCP." if profile_prompt else "Implement DEMO-1"
        plan = await engine.planner.generate("demo:1")
        assert plan["status"] == "generating"
        plan = await generated(engine, plan)
        assert plan["status"] == "draft"
        assert [(v["number"], v["author"], v["content"]) for v in plan["versions"]] == [(1, "agent", PLAN)]
        assert RecordingSession.read_only == [True]
        assert "do not modify" in RecordingSession.prompts[0] and expected in RecordingSession.prompts[0]
        if profile_prompt:
            assert "Implement DEMO-1" not in RecordingSession.prompts[0]
        # The disposable worktree is gone.
        assert not list((tmp_path / "demo-workspaces").glob("plan-*"))

        plan = await engine.planner.edit(plan["id"], PLAN + "\n3. Documenter.")
        assert (plan["status"], plan["versions"][-1]["author"]) == ("draft", "operator")
        with pytest.raises(FactoryError, match="Validate the plan"):
            await engine.decide("demo:1", "approve", plan_id=plan["id"])
        plan = await engine.planner.validate(plan["id"])
        assert (plan["status"], plan["validated_version"]) == ("validated", 2)

        run = await engine.decide("demo:1", "approve", plan_id=plan["id"])
        assert (run["plan_id"], run["plan_version"]) == (plan["id"], 2)
        await engine.tick()
        await asyncio.wait_for(asyncio.gather(*list(engine.running.values()), return_exceptions=True), 10)
        prompt = RecordingSession.prompts[-1]
        assert prompt.startswith(expected) and prompt.endswith("3. Documenter.")
        assert RecordingSession.read_only[-1] is False
        assert store.get("runs", run["id"])["status"] == "awaiting_review"
        # A correction keeps the plan; once the plan changes, it must be launched again.
        await engine.planner.edit(plan["id"], "Autre plan")
        with pytest.raises(FactoryError, match="plan changed"):
            await engine.decide("demo:1", "correct", "Plus court")
    finally:
        await engine.close()
        store.close()


async def test_editing_the_plan_makes_a_queued_run_stale(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        plan = await generated(engine, await engine.planner.generate("demo:1"))
        await engine.planner.validate(plan["id"])
        run = await engine.decide("demo:1", "approve", plan_id=plan["id"])
        await engine.planner.edit(plan["id"], "Un autre plan")
        await engine.tick(force=True)
        assert store.get("runs", run["id"])["status"] == "stale"
        assert not engine.running
    finally:
        await engine.close()
        store.close()


async def test_ticket_change_makes_plan_obsolete_but_board_moves_do_not(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        plan = await generated(engine, await engine.planner.generate("demo:1"))
        await engine.planner.validate(plan["id"])
        issue = engine.sources["demo"]["adapter"].issues[0]
        issue.labels = ["moved"]
        await engine.tick(force=True)
        assert engine.planner.get(plan["id"])["status"] == "validated"
        issue.description = "New requirements"
        await engine.tick(force=True)
        assert engine.planner.get(plan["id"])["status"] == "obsolete"
        with pytest.raises(FactoryError):
            await engine.decide("demo:1", "approve", plan_id=plan["id"])
        # A revision answers the new request: the plan is a draft again.
        plan = await generated(engine, await engine.planner.revise(plan["id"], "Tenir compte du changement"))
        assert plan["status"] == "draft" and len(plan["versions"]) == 2
        prompt = RecordingSession.prompts[-1]
        assert "New requirements" in prompt and PLAN in prompt and "Tenir compte du changement" in prompt
    finally:
        await engine.close()
        store.close()


async def test_failed_generation_slots_cancel_and_restart(tmp_path):
    RecordingSession.answer = "   "
    store, engine = await setup(tmp_path)
    try:
        plan = await generated(engine, await engine.planner.generate("demo:1"))
        assert (plan["status"], plan["error"]["code"]) == ("failed", "plan_empty")
        with pytest.raises(FactoryError, match="Generate the plan again"):
            await engine.planner.revise(plan["id"], "Encore")
    finally:
        await engine.close()
        store.close()

    store, engine = await setup(tmp_path / "slow", SlowSession)
    try:
        first = await engine.planner.generate("demo:1")
        await engine.planner.generate("demo:2")
        # Planning uses agent slots: none is left for a third agent.
        with pytest.raises(FactoryError, match="agent slot"):
            await engine.planner.generate("demo:3")
        run = await engine.decide("demo:3", "approve")
        await engine.tick()
        assert run["id"] not in engine.running
        with pytest.raises(FactoryError, match="already working"):
            await engine.planner.edit(first["id"], "Manuel")
        plan = await engine.planner.cancel(first["id"])
        assert (plan["status"], plan["error"]["code"]) == ("failed", "operator_canceled")
        await engine.tick()
        assert run["id"] in engine.running
    finally:
        await engine.close()
        store.close()

    # A generation cut by a restart is reported, not left "generating".
    store = Store(tmp_path / "restart")
    store.put("plans", "p", {"id": "p", "issue_id": "demo:1", "status": "generating", "versions": []})
    engine = Orchestrator(store, demo=True, backend=await configure_demo(store), session_factory=SlowSession)
    try:
        await engine.start()
        assert store.get("plans", "p")["status"] == "failed"
        assert store.get("plans", "p")["error"]["code"] == "host_restarted"
    finally:
        await engine.close()
        store.close()


def test_workflow_places_the_plan_or_appends_it(tmp_path, workflow):
    issue = Issue(id="1", identifier="T-1", title="Title", state="Ready", dispatchable=True)
    assert workflow.render(issue, None, "") == "Title "
    assert workflow.render(issue, None, "Do it").endswith(
        "Approved implementation plan (follow it):\n\nDo it"
    )
    path = tmp_path / "PLACED.md"
    path.write_text(
        "---\ntracker:\n  kind: demo\n  active_states: [Ready]\n  terminal_states: [Done]\n---\n"
        "{% if plan %}Plan: {{ plan }}{% endif %} {{ issue.title }}\n",
        encoding="utf-8",
    )
    placed = Workflow(path)
    assert placed.render(issue, None, "Do it") == "Plan: Do it Title"
    assert placed.render(issue, None) == " Title"


async def test_read_only_client_refuses_writes_and_keeps_the_proposed_plan():
    events = []

    async def emit(value):
        events.append(value)

    backend = SimpleNamespace(isolated=True)
    client = ACPClient(backend, "plan", emit, read_only=True)
    options = [
        PermissionOption(option_id="yes", name="Yes", kind="allow_once"),
        PermissionOption(option_id="no", name="No", kind="reject_once"),
    ]
    with pytest.raises(RequestError):
        await client.write_text_file("s", "/workspace/a.txt", "x")
    edit = await client.request_permission("s", ToolCallUpdate(tool_call_id="e", kind="edit"), options)
    assert edit.outcome.option_id == "no"
    leave = await client.request_permission(
        "s", ToolCallUpdate(tool_call_id="m", kind="switch_mode", raw_input={"plan": "# Plan"}), options
    )
    assert leave.outcome.option_id == "no" and client.proposed_plan == "# Plan"
    unknown = await client.request_permission("s", ToolCallUpdate(tool_call_id="u"), options[:1])
    assert unknown.outcome.outcome == "cancelled"
    # Looking around stays possible in an isolated sandbox.
    command = await client.request_permission("s", ToolCallUpdate(tool_call_id="c", kind="execute"), options)
    assert command.outcome.option_id == "yes"
    assert [e["event"] for e in events].count("permission_refused") == 2
    assert [e["tool_call_id"] for e in events if e["event"] == "plan_submitted"] == ["m"]
    assert "write_refused" in [e["event"] for e in events]


@pytest.mark.parametrize(
    "proposal,stop,error",
    [
        (PLAN, "cancelled", None),
        (PLAN, "end_turn", None),
        ("  ", "cancelled", "turn_cancelled"),
        (PLAN, "max_tokens", "turn_max_tokens"),
        (PLAN, "operator", "operator_canceled"),
    ],
)
async def test_plan_handoff_keeps_the_draft_without_allowing_edits(tmp_path, proposal, stop, error):
    class Handoff(ACPSession):
        async def start(self):
            self.session_id = "planning"
            self.conn = SimpleNamespace(prompt=self.prompt)
            self.proc = SimpleNamespace(returncode=None)

        async def prompt(self, session_id, **kwargs):
            self.client.text = "I will look into this."
            decision = await self.client.request_permission(
                session_id,
                ToolCallUpdate(
                    tool_call_id="exit",
                    title="Approve Plan",
                    kind="switch_mode",
                    raw_input={"plan": proposal},
                ),
                [
                    PermissionOption(option_id="yes", name="Start coding", kind="allow_once"),
                    PermissionOption(option_id="no", name="Keep planning", kind="reject_once"),
                ],
            )
            assert decision.outcome.option_id == "no"
            if stop == "operator":
                raise asyncio.CancelledError
            return SimpleNamespace(stop_reason=stop, usage=None)

        async def close(self):
            pass

    store, engine = await setup(tmp_path, Handoff)
    try:
        plan = await generated(engine, await engine.planner.generate("demo:1"))
        assert not plan["validated_version"] and not store.all("runs")
        if error:
            assert plan["status"] == "failed" and plan["error"]["code"] == error
            assert not plan["versions"]
        else:
            assert plan["status"] == "draft" and plan["error"] is None
            assert [v["content"] for v in plan["versions"]] == [PLAN]
            assert any(e["event"] == "plan_submitted" for e in store.events())
            assert (await engine.planner.validate(plan["id"]))["validated_version"] == 1
    finally:
        await engine.close()
        store.close()


async def test_real_demo_agent_plans_in_plan_mode_without_writing(tmp_path):
    store, engine = await setup(tmp_path, ACPSession)
    try:
        plan = await generated(engine, await engine.planner.generate("demo:1"))
        assert plan["status"] == "draft", plan["error"]
        assert "## Étapes" in plan["versions"][0]["content"]
        assert not (tmp_path / "demo-repository" / "greetings.py").exists()
        modes = [e.get("mode") for e in store.events() if e.get("event") == "plan_mode"]
        assert modes == ["plan"]
    finally:
        await engine.close()
        store.close()


async def test_local_discard_removes_worktree_and_branch(tmp_path):
    path = tmp_path / "repository"
    path.mkdir()
    await process(["git", "init", str(path)])
    (path / "a.txt").write_text("a", encoding="utf-8")
    await process(["git", "-C", str(path), "add", "."])
    await process(
        ["git", "-C", str(path), "-c", "user.name=T", "-c", "user.email=t@localhost", "commit", "-m", "a"]
    )
    source = Source(id="s", workflow="unused", repository=str(path))
    backend = LocalBackend(tmp_path / "data", Settings(), "a" * 16)
    workspace = await backend.prepare("plan-x", source, await source_sha(source))
    assert workspace.branch in (await process(["git", "-C", str(path), "branch"])).decode()
    await backend.discard("plan-x")
    assert not Path(workspace.path).exists()
    assert workspace.branch not in (await process(["git", "-C", str(path), "branch"])).decode()


def wait_for(callback, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if value := callback():
            return value
        time.sleep(0.1)
    raise AssertionError("Condition did not become true")


def test_plan_api(tmp_path):
    with TestClient(
        create_app(tmp_path, demo=True, token=TOKEN), headers={"Authorization": f"Bearer {TOKEN}"}
    ) as client:
        key = wait_for(lambda: client.get("/api/v1/issues").json())[0]["id"]
        created = client.post(f"/api/v1/issues/{key}/plans")
        assert created.status_code == 201, created.text
        plan_id = created.json()["id"]
        plan = wait_for(
            lambda: (
                value
                if (value := client.get(f"/api/v1/plans/{plan_id}").json())["status"] != "generating"
                else None
            ),
        )
        assert plan["status"] == "draft", plan
        kinds = [e["event"] for e in plan["events"]]
        assert kinds[0] == "generation_started" and kinds[-1] == "generation_finished", kinds
        assert "preparing_workspace" in kinds
        assert plan["events"][-1]["status"] == "draft"
        listed = client.get("/api/v1/plans", params={"issue_id": key}).json()
        assert [p["id"] for p in listed] == [plan_id]
        assert "events" not in listed[0]
        assert client.get("/api/v1/plans", params={"issue_id": "other"}).json() == []
        edited = client.put(f"/api/v1/plans/{plan_id}", json={"content": "# Plan revu"})
        assert edited.json()["versions"][-1]["author"] == "operator"
        assert client.post(f"/api/v1/plans/{plan_id}/revise", json={"comment": ""}).status_code == 422
        refused = client.post(
            f"/api/v1/issues/{key}/decision", json={"action": "approve", "plan_id": plan_id}
        )
        assert refused.status_code == 409
        assert client.post(f"/api/v1/plans/{plan_id}/validate").json()["status"] == "validated"
        assert client.post(f"/api/v1/plans/{plan_id}/validate").status_code == 409
        run = client.post(f"/api/v1/issues/{key}/decision", json={"action": "approve", "plan_id": plan_id})
        assert run.status_code == 200 and run.json()["plan_id"] == plan_id
        assert client.get("/api/v1/plans/unknown").status_code == 404


async def test_planning_session_gets_the_profile_mcp_servers_and_redacts_their_secrets(tmp_path, monkeypatch):
    from dark_factory.domain import AgentProfile, McpServer, Settings

    monkeypatch.setenv("PLAN_DOCS_TOKEN", "plan-secret-value")
    received = {}

    class Session(RecordingSession):
        answer = "Use plan-secret-value carefully"

        def __init__(self, backend, name, profile, config, emit, mcp_servers=(), *, read_only=False):
            super().__init__(backend, name, profile, config, emit, mcp_servers, read_only=read_only)
            received["servers"] = mcp_servers

    store = Store(tmp_path)
    backend = await configure_demo(store)
    server = McpServer(name="docs", command="docs-mcp", secret_env={"TOKEN": "$PLAN_DOCS_TOKEN"})
    settings = store.settings()
    store.save_settings(
        Settings.model_validate(
            {**settings.model_dump(), "profiles": [AgentProfile(mcp_servers=[server]).model_dump()]}
        )
    )
    engine = Orchestrator(store, demo=True, backend=backend, session_factory=Session)
    try:
        await engine.configure_sources()
        await engine.tick(force=True)
        plan = await generated(engine, await engine.planner.generate("demo:1"))
        assert [(s.name, env) for s, env in received["servers"]] == [("docs", {"TOKEN": "plan-secret-value"})]
        assert Session.read_only == [True]
        assert plan["versions"][-1]["content"] == "Use [REDACTED] carefully"
    finally:
        await engine.close()
        store.close()
