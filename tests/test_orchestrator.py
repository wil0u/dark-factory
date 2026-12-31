import asyncio
import time

import pytest

from dark_factory.demo import configure_demo
from dark_factory.domain import FactoryError, Issue, Settings, Source
from dark_factory.orchestrator import Orchestrator, safe_error
from dark_factory.store import Store


class WaitingSession:
    def __init__(self, backend, name, profile, config, emit, mcp_servers=()):
        self.emit = emit

    async def start(self):
        await self.emit({"event": "session_started", "session_id": "controlled-test-session"})

    async def turn(self, prompt):
        await asyncio.Event().wait()

    async def close(self):
        pass


class FailingSession(WaitingSession):
    async def turn(self, prompt):
        raise FactoryError("response_timeout", "Temporary failure", retryable=True)


async def setup(tmp_path, session=WaitingSession):
    store = Store(tmp_path)
    backend = await configure_demo(store)
    engine = Orchestrator(store, demo=True, backend=backend, session_factory=session)
    await engine.configure_sources()
    await engine.tick(force=True)
    return store, engine


async def settled(engine):
    # Do not hold the orchestration lock while workers finalize.
    await asyncio.wait_for(asyncio.gather(*list(engine.running.values()), return_exceptions=True), 10)


async def test_context_change_invalidates_queued_approval(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        run = await engine.decide("demo:1", "approve")
        engine.sources["demo"]["adapter"].issues[0].title = "Changed requirements"
        await engine.tick(force=True)
        assert store.get("runs", run["id"])["status"] == "stale"
        assert not engine.running
    finally:
        await engine.close()
        store.close()


async def test_cancel_immediately_after_dispatch_releases_claim(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        run = await engine.decide("demo:1", "approve")
        await engine.tick()
        assert run["id"] in engine.running
        await engine.decide("demo:1", "cancel")
        await settled(engine)
        assert not engine.running
        assert store.get("runs", run["id"])["status"] == "interrupted"
        assert store.get("runs", run["id"])["error"]["code"] == "operator_canceled"
    finally:
        await engine.close()
        store.close()


async def test_assignment_change_cancels_running_worker(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        run = await engine.decide("demo:1", "approve")
        await engine.tick()
        engine.sources["demo"]["adapter"].issues[0].dispatchable = False
        await engine.tick(force=True)
        await settled(engine)
        assert store.get("runs", run["id"])["error"]["code"] == "eligibility_changed"
        assert store.get("runs", run["id"])["status"] == "interrupted"
    finally:
        await engine.close()
        store.close()


async def test_refresh_failure_preserves_running_worker(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        run = await engine.decide("demo:1", "approve")
        await engine.tick()

        async def fail(ids):
            raise FactoryError("tracker_transport_error", "Unavailable", retryable=True)

        engine.sources["demo"]["adapter"].fetch_issues_by_ids = fail
        await engine.tick(force=True)
        assert run["id"] in engine.running
        assert engine.sources["demo"]["error"]["code"] == "tracker_transport_error"
    finally:
        await engine.close()
        store.close()


async def test_transient_failure_queues_bounded_retry(tmp_path):
    store, engine = await setup(tmp_path, FailingSession)
    try:
        run = await engine.decide("demo:1", "approve")
        await engine.tick()
        await settled(engine)
        current = store.get("runs", run["id"])
        assert current["status"] == "retrying"
        assert current["attempt"] == 1
        assert 0 < current["due_at"] - time.time() <= 10
        assert not engine.running
    finally:
        await engine.close()
        store.close()


async def test_state_concurrency_limit_and_priority(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        engine.sources["demo"]["workflow"].config.agent.max_concurrent_agents_by_state = {"ready": 1}
        lower = await engine.decide("demo:2", "approve")
        higher = await engine.decide("demo:1", "approve")
        # Direct dispatch preserves the test's in-memory limit (tick reloads file configuration).
        async with engine.lock:
            await engine.dispatch()
        assert list(engine.running) == [higher["id"]]
        assert store.get("runs", lower["id"])["status"] == "queued"
    finally:
        await engine.close()
        store.close()


async def test_invalid_reload_leaves_running_worker_and_blocks_new_work(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        first = await engine.decide("demo:1", "approve")
        await engine.tick()
        second = await engine.decide("demo:2", "approve")
        path = engine.sources["demo"]["workflow"].path
        path.write_text("---\ntracker: [\n---\ninvalid")
        await engine.tick(force=True)
        assert first["id"] in engine.running
        assert second["id"] not in engine.running
        assert engine.sources["demo"]["workflow"].error
    finally:
        await engine.close()
        store.close()


async def test_queued_work_requires_explicit_resume_after_restart(tmp_path):
    store, engine = await setup(tmp_path)
    await engine.decide("demo:1", "approve")
    await engine.close()
    store.close()
    store = Store(tmp_path)
    backend = await configure_demo(store)
    engine = Orchestrator(store, demo=True, backend=backend)
    try:
        await engine.start()
        assert store.get("issues", "demo:1")["status"] == "interrupted"
        assert not engine.running
    finally:
        await engine.close()
        store.close()


def test_acp_errors_are_named_without_agent_details():
    from acp import RequestError

    error = safe_error(RequestError.auth_required({"token": "leak"}))
    assert error["code"] == "agent_auth_required" and "leak" not in str(error)
    unknown = safe_error(RequestError(-31999, "secret prompt"))
    assert unknown["code"] == "agent_request_error" and "secret" not in unknown["message"]
    assert safe_error(ValueError("secret"))["code"] == "operation_failed"


async def test_closed_ticket_is_completed_not_back_to_examine(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        item = store.get("issues", "demo:1")
        item.update(status="reviewed", decision_fingerprint="previous")
        store.put("issues", "demo:1", item)
        issue = engine.sources["demo"]["adapter"].issues[0]
        issue.state = "Done"  # The pull request was merged and closed the issue.
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["status"] == "completed"
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["status"] == "completed"

        issue.state = "Ready"  # Reopened on the board: back to the operator.
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["status"] == "detected"
    finally:
        await engine.close()
        store.close()


class ReportingSession(WaitingSession):
    """Answers each turn with a numbered report and records the prompts it was given."""

    prompts: list = []

    def __init__(self, backend, name, profile, config, emit, mcp_servers=(), **kwargs):
        self.emit = emit

    async def turn(self, prompt):
        type(self).prompts.append(prompt)
        return f"Report {len(type(self).prompts)}: changed greet.py"


async def test_correction_gives_the_agent_the_history_of_earlier_runs(tmp_path):
    ReportingSession.prompts = []
    store, engine = await setup(tmp_path, ReportingSession)
    try:
        first = await engine.decide("demo:1", "approve")
        await engine.tick()
        await settled(engine)
        assert "Previous work" not in ReportingSession.prompts[-1]

        second = await engine.decide("demo:1", "correct", "Rename greet to hello")
        assert second["previous_run_id"] == first["id"]
        await engine.tick()
        await settled(engine)
        prompt = ReportingSession.prompts[-1]
        assert "Previous work on this task" in prompt and "Report 1: changed greet.py" in prompt
        assert prompt.endswith("Operator correction:\nRename greet to hello")

        await engine.decide("demo:1", "correct", "Add a test")
        await engine.tick()
        await settled(engine)
        prompt = ReportingSession.prompts[-1]
        # Every earlier correction and report, oldest first, then the new correction.
        history = prompt[prompt.index("Previous work") : prompt.index("Operator correction:\nAdd a test")]
        assert history.index("Report 1") < history.index("Rename greet to hello") < history.index("Report 2")
        assert "### Run 1" in history and "### Run 2" in history

        # A new approval starts afresh.
        fresh = await engine.decide("demo:1", "approve")
        assert fresh["previous_run_id"] is None
    finally:
        await engine.close()
        store.close()


async def setup_auto(tmp_path, labels=("agent-ready",), session=WaitingSession, *, max_concurrent=2):
    store = Store(tmp_path)
    backend = await configure_demo(store)
    settings = store.settings()
    updated = settings.model_copy(
        update={
            "max_concurrent_agents": max_concurrent,
            "sources": [settings.sources[0].model_copy(update={"auto_approve_labels": list(labels)})],
        }
    )
    store.save_settings(updated)
    engine = Orchestrator(store, demo=True, backend=backend, session_factory=session)
    await engine.configure_sources()
    return store, engine


async def test_auto_approve_starts_tagged_ticket_and_leaves_untagged_manual(tmp_path):
    store, engine = await setup_auto(tmp_path, labels=["agent-ready"])
    try:
        adapter = engine.sources["demo"]["adapter"]
        adapter.issues[0].labels = ["agent-ready", "demo"]
        adapter.issues[1].labels = ["demo", "ready"]
        await engine.tick(force=True)

        tagged = store.get("issues", "demo:1")
        untagged = store.get("issues", "demo:2")
        assert tagged["status"] == "running" and tagged["run_id"] in engine.running
        assert untagged["status"] == "detected" and untagged["run_id"] is None

        run = store.run_with_events(tagged["run_id"])
        assert run["trigger"] == "auto" and run["trigger_label"] == "agent-ready"
        assert any(e["event"] == "auto_approved" and e["label"] == "agent-ready" for e in run["events"])
        assert any(
            e["event"] == "auto_approved"
            and e["issue_id"] == "demo:1"
            and e["run_id"] == tagged["run_id"]
            and e["label"] == "agent-ready"
            for e in store.events(0)
        )

        # Adding the tag later on a detected ticket triggers auto-start on the next poll.
        adapter.issues[1].labels = ["agent-ready", "demo"]
        await engine.tick(force=True)
        later = store.get("issues", "demo:2")
        assert later["status"] == "running" and later["run_id"] in engine.running
        assert store.get("runs", later["run_id"])["trigger"] == "auto"
    finally:
        await engine.close()
        store.close()


async def test_auto_approve_empty_keeps_all_tickets_manual(tmp_path):
    store, engine = await setup_auto(tmp_path, labels=[])
    try:
        engine.sources["demo"]["adapter"].issues[0].labels = ["demo", "agent-ready"]
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["status"] == "detected"
        assert not engine.running
    finally:
        await engine.close()
        store.close()


async def test_auto_approve_respects_eligibility_and_assignment_guards(tmp_path):
    store, engine = await setup_auto(tmp_path, labels=["agent-ready"])
    try:
        adapter = engine.sources["demo"]["adapter"]
        workflow = engine.sources["demo"]["workflow"]
        workflow.config.tracker.required_labels = ["verified"]
        # 1: dispatchable=False, 2: inactive state, 3: missing required_labels
        adapter.issues[0].labels = ["demo", "agent-ready", "verified"]
        adapter.issues[0].dispatchable = False
        adapter.issues[1].labels = ["demo", "agent-ready", "verified"]
        adapter.issues[1].state = "Backlog"
        adapter.issues[2].labels = ["demo", "agent-ready"]
        # 4: assigned to someone else
        adapter.issues.append(
            Issue(
                id="demo:4",
                identifier="DEMO-4",
                title="Other person's ticket",
                state="Ready",
                dispatchable=True,
                assignee_id="someone-else",
                labels=["demo", "agent-ready", "verified"],
            )
        )
        # Direct poll + auto_approve + dispatch to preserve the in-memory required_labels.
        async with engine.lock:
            await engine.poll("demo", engine.sources["demo"])
            await engine.auto_approve()
            await engine.dispatch()
        assert not engine.running
        for issue_id in ("demo:1", "demo:2", "demo:3"):
            item = store.get("issues", issue_id)
            assert item is None or item["run_id"] is None
        assert store.get("issues", "demo:4") is None
    finally:
        await engine.close()
        store.close()


async def test_auto_approve_respects_concurrency_limits_and_priority(tmp_path):
    store, engine = await setup_auto(tmp_path, labels=["agent-ready"], max_concurrent=1)
    try:
        adapter = engine.sources["demo"]["adapter"]
        adapter.issues[0].labels = ["agent-ready", "demo"]  # priority 1
        adapter.issues[1].labels = ["agent-ready", "demo"]  # priority 2
        await engine.tick(force=True)
        first = store.get("issues", "demo:1")
        second = store.get("issues", "demo:2")
        assert first["status"] == "running" and list(engine.running) == [first["run_id"]]
        assert second["status"] == "queued" and store.get("runs", second["run_id"])["trigger"] == "auto"
    finally:
        await engine.close()
        store.close()


async def test_auto_approve_never_loops_after_review_cancel_failure_ignore_or_restart(tmp_path):
    class QuickSession(WaitingSession):
        async def turn(self, prompt):
            return "Done"

    class HardFailSession(WaitingSession):
        async def turn(self, prompt):
            raise FactoryError("hard_error", "Permanent failure", retryable=False)

    # 1. Completed -> awaiting_review -> reviewed (even after title tweak with tag still present).
    store, engine = await setup_auto(tmp_path / "reviewed", labels=["agent-ready"], session=QuickSession)
    try:
        adapter = engine.sources["demo"]["adapter"]
        adapter.issues[0].labels = ["agent-ready", "demo"]
        await engine.tick(force=True)
        await settled(engine)
        first_run = store.get("issues", "demo:1")["run_id"]
        assert store.get("issues", "demo:1")["status"] == "awaiting_review"
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["run_id"] == first_run

        await engine.decide("demo:1", "review")
        adapter.issues[0].title = "Minor typo fix"
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["status"] == "detected"
        assert store.get("issues", "demo:1")["run_id"] == first_run
        assert not engine.running

        # Ignored ticket with tag added later stays manual.
        await engine.decide("demo:2", "ignore")
        adapter.issues[1].labels = ["agent-ready", "demo"]
        await engine.tick(force=True)
        assert store.get("issues", "demo:2")["status"] == "ignored"
        assert store.get("issues", "demo:2")["run_id"] is None
        assert not engine.running
    finally:
        await engine.close()
        store.close()

    # 2. Canceled ticket stays interrupted.
    store, engine = await setup_auto(tmp_path / "cancel", labels=["agent-ready"], session=WaitingSession)
    try:
        engine.sources["demo"]["adapter"].issues[0].labels = ["agent-ready", "demo"]
        await engine.tick(force=True)
        first_run = store.get("issues", "demo:1")["run_id"]
        await engine.decide("demo:1", "cancel")
        await settled(engine)
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["status"] == "interrupted"
        assert store.get("issues", "demo:1")["run_id"] == first_run
        assert not engine.running
    finally:
        await engine.close()
        store.close()

    # 3. Failed ticket stays failed.
    store, engine = await setup_auto(tmp_path / "fail", labels=["agent-ready"], session=HardFailSession)
    try:
        engine.sources["demo"]["adapter"].issues[0].labels = ["agent-ready", "demo"]
        await engine.tick(force=True)
        await settled(engine)
        first_run = store.get("issues", "demo:1")["run_id"]
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["status"] == "failed"
        assert store.get("issues", "demo:1")["run_id"] == first_run
        assert not engine.running
    finally:
        await engine.close()
        store.close()

    # 4. Restarted host requires explicit resume even with tag present.
    restart_dir = tmp_path / "restart"
    store, engine = await setup_auto(restart_dir, labels=["agent-ready"], session=WaitingSession)
    engine.sources["demo"]["adapter"].issues[0].labels = ["agent-ready", "demo"]
    await engine.tick(force=True)
    await engine.close()
    store.close()

    store = Store(restart_dir)
    backend = await configure_demo(store)
    settings = store.settings()
    store.save_settings(
        settings.model_copy(
            update={
                "sources": [settings.sources[0].model_copy(update={"auto_approve_labels": ["agent-ready"]})]
            }
        )
    )
    engine = Orchestrator(store, demo=True, backend=backend, session_factory=WaitingSession)
    try:
        await engine.start()
        engine.sources["demo"]["adapter"].issues[0].labels = ["agent-ready", "demo"]
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["status"] == "interrupted"
        assert not engine.running
    finally:
        await engine.close()
        store.close()


async def test_removing_auto_approve_tag_while_queued_marks_run_stale(tmp_path):
    store, engine = await setup_auto(tmp_path, labels=["agent-ready"], max_concurrent=1)
    try:
        adapter = engine.sources["demo"]["adapter"]
        adapter.issues[0].labels = ["agent-ready", "demo"]
        adapter.issues[1].labels = ["agent-ready", "demo"]
        await engine.tick(force=True)
        queued_run = store.get("issues", "demo:2")["run_id"]
        assert store.get("runs", queued_run)["status"] == "queued"

        adapter.issues[1].labels = ["demo"]
        await engine.tick(force=True)
        assert store.get("runs", queued_run)["status"] == "stale"
        assert queued_run not in engine.running
        assert store.get("issues", "demo:2")["run_id"] == queued_run
    finally:
        await engine.close()
        store.close()


async def test_auto_approve_failure_emits_once_and_does_not_block_other_tickets(tmp_path):
    store, engine = await setup_auto(tmp_path, labels=["agent-ready"])
    try:
        # Cached discovery says this agent has no ACP model switching, while default_model is set.
        profile = engine.settings.profiles[0].model_copy(update={"default_model": "bad-model"})
        await engine.save_settings(engine.settings.model_copy(update={"profiles": [profile]}))
        engine.remember_models(profile, None)

        adapter = engine.sources["demo"]["adapter"]
        adapter.issues[0].labels = ["agent-ready", "demo"]
        adapter.issues[1].labels = ["agent-ready", "demo"]
        await engine.tick(force=True)
        await engine.tick(force=True)

        failed_events = [e for e in store.events(0) if e["event"] == "auto_approve_failed"]
        assert sorted((e["issue_id"], e["error"]["code"]) for e in failed_events) == [
            ("demo:1", "model_unsupported"),
            ("demo:2", "model_unsupported"),
        ]
        assert store.get("issues", "demo:1")["status"] == "detected"
        assert store.get("issues", "demo:2")["status"] == "detected"
        assert not engine.running
    finally:
        await engine.close()
        store.close()


async def test_auto_approve_skips_ticket_with_generating_plan(tmp_path):
    store, engine = await setup_auto(tmp_path, labels=["agent-ready"])
    try:
        store.put(
            "plans",
            "plan-gen",
            {
                "id": "plan-gen",
                "issue_id": "demo:1",
                "source_id": "demo",
                "status": "generating",
                "versions": [],
            },
        )
        engine.sources["demo"]["adapter"].issues[0].labels = ["demo", "agent-ready"]
        await engine.tick(force=True)
        assert store.get("issues", "demo:1")["status"] == "detected"
        assert store.get("issues", "demo:1")["run_id"] is None
        assert not engine.running
    finally:
        await engine.close()
        store.close()


async def test_auto_approve_is_tracker_adapter_agnostic(tmp_path):
    class MinimalCustomTracker:
        def __init__(self, issues):
            self._issues = issues

        async def current_user(self):
            return {"id": "custom-user", "name": "Custom"}

        async def boards(self):
            return []

        async def fetch_issues_by_states(self, states):
            return list(self._issues)

        async def fetch_issues_by_ids(self, ids):
            return [i for i in self._issues if i.id in ids]

        async def close(self):
            pass

    store = Store(tmp_path)
    backend = await configure_demo(store)
    demo_source = store.settings().sources[0]
    custom_source = Source(
        id="custom",
        source_config=demo_source.source_config,
        repository=demo_source.repository,
        base_ref=demo_source.base_ref,
        profile=demo_source.profile,
        auto_approve_labels=["agent-ready"],
    )
    store.save_settings(Settings(sources=[custom_source], profiles=store.settings().profiles))
    custom_issues = [
        Issue(
            id="jira:1",
            identifier="PROJ-1",
            title="Auto from custom tracker",
            state="Ready",
            dispatchable=True,
            assignee_id="custom-user",
            labels=["Agent-Ready"],
        ),
        Issue(
            id="jira:2",
            identifier="PROJ-2",
            title="Manual from custom tracker",
            state="Ready",
            dispatchable=True,
            assignee_id="custom-user",
            labels=["backend"],
        ),
    ]
    engine = Orchestrator(
        store,
        demo=True,
        backend=backend,
        tracker_factory=lambda cfg: MinimalCustomTracker(custom_issues),
        session_factory=WaitingSession,
    )
    try:
        await engine.configure_sources()
        await engine.tick(force=True)
        auto_item = store.get("issues", "jira:1")
        manual_item = store.get("issues", "jira:2")
        assert auto_item["status"] == "running"
        assert store.get("runs", auto_item["run_id"])["trigger"] == "auto"
        assert store.get("runs", auto_item["run_id"])["trigger_label"] == "agent-ready"
        assert manual_item["status"] == "detected" and manual_item["run_id"] is None
    finally:
        await engine.close()
        store.close()


async def waiting(engine, run, name):
    async with asyncio.timeout(10), engine.capacity:
        await engine.capacity.wait_for(lambda: any(key[:2] == (run["id"], name) for key in engine.approvals))
        return next(key for key in engine.approvals if key[:2] == (run["id"], name))


@pytest.mark.parametrize("quota", ["global", "source", "state"])
async def test_approval_releases_then_reacquires_slot(tmp_path, quota):
    started = asyncio.Event()
    release = asyncio.Event()
    turns = []

    class Gate(WaitingSession):
        async def turn(self, prompt):
            turns.append(prompt)
            started.set()
            await release.wait()
            return "OK"

    store, engine = await setup(tmp_path, Gate)
    try:
        limits = engine.sources["demo"]["workflow"].config.agent
        if quota == "global":
            engine.settings.max_concurrent_agents = 1
        elif quota == "source":
            limits.max_concurrent_agents = 1
        else:
            limits.max_concurrent_agents_by_state = {"ready": 1}
        engine.settings.workflows_yaml = """
id: checks
steps:
  first: {type: approval, title: Review, prompt: 'Check {{ ticket.title }}'}
  second: {type: approval, title: Confirm, prompt: '{{ results.first.comment }}', depends_on: [first]}
  work: {type: acp, profile: dcode, prompt: go, depends_on: [second]}
"""
        a = await engine.decide("demo:1", "approve", workflow_id="checks")
        await engine.tick()
        key = await waiting(engine, a, "first")
        assert not turns and not engine.occupied
        await engine.decide_step(*key, "approve", "next")
        second = await waiting(engine, a, "second")
        assert store.steps(a["id"])[1]["prompt"] == "next"
        assert not turns
        b = await engine.decide("demo:2", "approve")
        await engine.tick()
        await asyncio.wait_for(started.wait(), 10)
        await engine.decide_step(*second, "approve")
        assert engine.occupied == {b["id"]}
        assert len(turns) == 1
        release.set()
        await settled(engine)
        assert turns[-1] == "go"
        assert store.steps(a["id"])[1]["result"]["decision"] == "approve"
        assert not engine.approvals and not engine.paused
    finally:
        await engine.close()
        store.close()


async def test_orphan_approval_and_shutdown(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        engine.settings.workflows_yaml = "id: x\nsteps:\n  a: {type: approval, title: Review, prompt: Check}"
        run = await engine.decide("demo:1", "approve", workflow_id="x")
        await engine.tick()
        await waiting(engine, run, "a")
        saved = store.get("runs", run["id"])
        step = store.steps(run["id"])[0]
        await engine.close()
        assert not engine.approvals and not engine.paused
        assert store.steps(run["id"])[0]["status"] == "interrupted"
        store.put("runs", run["id"], saved)
        store.save_step(run["id"], step)
        engine = Orchestrator(store, demo=True, backend=engine.backend)
        await engine.start()
        recovered = store.run_with_events(run["id"])
        assert recovered["status"] == recovered["steps"][0]["status"] == "interrupted"
        assert not recovered["steps"][0]["approval_id"] and "waiting_step" not in recovered
    finally:
        await engine.close()
        store.close()
