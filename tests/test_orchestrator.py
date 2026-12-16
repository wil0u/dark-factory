import asyncio
import time

from dark_factory.demo import configure_demo
from dark_factory.domain import FactoryError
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
