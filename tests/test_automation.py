import sqlite3
import time
from unittest.mock import AsyncMock

import pytest
from test_orchestrator import WaitingSession, setup_auto

from dark_factory import automation
from dark_factory.config import TrackerConfig
from dark_factory.domain import AgentProfile, AutoLaunchRule, FactoryError, Source, digest
from dark_factory.orchestrator import Orchestrator, routing_hash
from dark_factory.store import Store


async def tagged(tmp_path):
    store, engine = await setup_auto(tmp_path, labels=["agent-ready"])
    adapter = engine.sources["demo"]["adapter"]
    adapter.issues[0].labels = ["agent-ready", "demo", "keep"]
    await engine.poll("demo", engine.sources["demo"])
    return store, engine, adapter


def test_rules_normalize_migrate_and_resolve_without_changing_old_hashes():
    source = Source(
        id="a",
        workflow="w",
        repository="r",
        profile="claude",
        auto_approve_labels=["READY", "legacy"],
        auto_launch_rules=[AutoLaunchRule(tag=" Ready ", profile="reviewer")],
    )
    assert [(r.tag, r.profile) for r in source.launch_rules] == [("ready", "reviewer"), ("legacy", None)]
    assert source.resolve_launch(["READY", " ready "]) == ("reviewer", ["ready"])
    with pytest.raises(FactoryError, match="plusieurs profils"):
        source.resolve_launch(["ready", "legacy"])
    plain = Source(id="a", workflow="w", repository="r")
    assert routing_hash(plain) == digest(
        {"id": "a", "workflow": "w", "repository": "r", "profile": "dcode", "base_ref": "HEAD"}
    )
    assert routing_hash(source.model_copy(update={"auto_launch_rules": []})) == digest(
        {
            "id": "a",
            "workflow": "w",
            "repository": "r",
            "profile": "claude",
            "base_ref": "HEAD",
            "auto_approve_labels": source.auto_approve_labels,
        }
    )


@pytest.mark.parametrize(
    "kind,provider,required",
    [
        ("github", {"active_labels": ["ready"]}, []),
        ("gitlab", {"active_columns": ["Ready"]}, []),
        ("azure_devops", {}, ["ready"]),
    ],
)
def test_implicit_eligibility_tags_cannot_trigger(kind, provider, required):
    source = Source(id="a", workflow="w", repository="r", auto_approve_labels=["ready"])
    tracker = TrackerConfig(
        kind=kind, provider=provider, active_states=[], terminal_states=[], required_labels=required
    )
    with pytest.raises(FactoryError) as error:
        automation.validate_rules(source, tracker, [AgentProfile()])
    assert error.value.code == "auto_launch_unsafe_tag"


async def test_profile_selection_conflict_and_missing_profile_are_visible(tmp_path):
    store, engine, adapter = await tagged(tmp_path)
    try:
        source = engine.sources["demo"]["source"]
        source.auto_approve_labels = []
        source.auto_launch_rules = [
            AutoLaunchRule(tag="agent-ready", profile="other"),
            AutoLaunchRule(tag="keep", profile="other"),
        ]
        await engine.auto_approve()
        assert store.get("issues", "demo:1")["auto_launch_status"]["error"]["code"] == "profile_not_found"
        engine.settings.profiles.append(
            AgentProfile(id="other", default_model="model-x", model_arg=["-m", "{model}"])
        )
        await engine.auto_approve()
        run = store.all("runs")[0]
        assert run["profile_id"] == "other" and run["model"] == "model-x"
        assert run["trigger_labels"] == ["agent-ready", "keep"]
        assert len(store.all("runs")) == 1
        run.update(status="failed", started_at="2026-01-01", final_message="preserved")
        store.put("runs", run["id"], run)
        item = store.get("issues", "demo:1")
        item["status"] = "failed"
        store.put("issues", item["id"], item)
        await automation.cleanup_tags(engine)
        source.auto_launch_rules.append(AutoLaunchRule(tag="conflict"))
        adapter.issues[0].labels = ["agent-ready", "demo", "conflict"]
        await engine.poll("demo", engine.sources["demo"])
        await engine.auto_approve()
        assert store.get("issues", "demo:1")["auto_launch_status"]["error"]["code"] == "auto_launch_conflict"
        assert len(store.all("runs")) == 1
    finally:
        await engine.close()
        store.close()


def put_plan(store, issue, status, *, created="2026-01-01", plan_id="plan"):
    plan = {
        "id": plan_id,
        "issue_id": issue.id,
        "status": status,
        "created_at": created,
        "issue_fingerprint": digest({"title": issue.title, "description": issue.description or ""}),
        "validated_version": 3,
        "versions": [{"number": 3, "content": "Approved exact plan"}],
    }
    store.put("plans", plan_id, plan)
    return plan


@pytest.mark.parametrize("status", ["draft", "generating", "obsolete", "failed"])
async def test_latest_unvalidated_plan_waits_even_when_an_older_plan_is_validated(tmp_path, status):
    store, engine, adapter = await tagged(tmp_path)
    try:
        put_plan(store, adapter.issues[0], "validated", plan_id="older")
        put_plan(store, adapter.issues[0], status, created="2026-02-01")
        await engine.auto_approve()
        assert store.all("runs") == []
        assert store.get("issues", "demo:1")["auto_launch_status"]["error"]["code"] == "auto_launch_migration"
        assert not store.consumed_tags("demo", "demo:1")
    finally:
        await engine.close()
        store.close()


async def test_manual_launch_ignores_history_and_legacy_queue_is_stale(tmp_path):
    store, engine, adapter = await tagged(tmp_path)
    try:
        put_plan(store, adapter.issues[0], "validated")
        await engine.auto_approve()
        assert not store.all("runs")
        run = await engine.decide("demo:1", "approve")
        assert "plan_id" not in run
        run.update(plan_id="plan", plan_version=3)
        store.put("runs", run["id"], run)
        await engine.dispatch()
        assert store.get("runs", run["id"])["status"] == "stale"
    finally:
        await engine.close()
        store.close()


@pytest.mark.parametrize("outcome", ["completed", "awaiting_review", "failed", "interrupted"])
async def test_terminal_cleanup_preserves_results_and_readding_tag_creates_independent_run(tmp_path, outcome):
    store, engine, adapter = await tagged(tmp_path)
    try:
        await engine.auto_approve()
        first = store.all("runs")[0]
        first.update(
            status=outcome, started_at="2026-01-01", final_message="Keep this result", session_id="first"
        )
        store.put("runs", first["id"], first)
        item = store.get("issues", "demo:1")
        item["status"] = outcome
        store.put("issues", item["id"], item)
        await automation.cleanup_tags(engine)
        assert adapter.issues[0].labels == ["demo", "keep"]
        assert not store.consumed_tags("demo", "demo:1")
        assert store.get("runs", first["id"])["tag_cleanup"]["status"] == "removed"
        assert any(e["event"] == "auto_launch_tags_removed" for e in store.run_events(first["id"]))
        await engine.auto_approve()
        assert len(store.all("runs")) == 1
        adapter.issues[0].labels.append("agent-ready")
        await engine.poll("demo", engine.sources["demo"])
        await engine.auto_approve()
        second = store.all("runs")[0]
        assert second["id"] != first["id"] and second["workspace_key"] != first["workspace_key"]
        assert second["session_id"] is None and second["previous_run_id"] is None
        saved = store.get("runs", first["id"])
        assert (saved["status"], saved["final_message"], saved["session_id"]) == (
            outcome,
            "Keep this result",
            "first",
        )
    finally:
        await engine.close()
        store.close()


async def test_cleanup_failure_survives_restart_and_retries_only_removal(tmp_path):
    store, engine, adapter = await tagged(tmp_path)
    await engine.auto_approve()
    run = store.all("runs")[0]
    run.update(status="failed", started_at="2026-01-01", final_message="done")
    store.put("runs", run["id"], run)
    item = store.get("issues", "demo:1")
    item["status"] = "failed"
    store.put("issues", item["id"], item)
    adapter.remove_labels = AsyncMock(side_effect=FactoryError("tracker_write_denied", "No permission"))
    await automation.cleanup_tags(engine)
    await engine.close()
    # Reuse the durable journal with a fresh orchestrator, as after a restart.
    replacement = Orchestrator(store, demo=True, backend=engine.backend, session_factory=WaitingSession)
    await replacement.configure_sources()
    new_adapter = replacement.sources["demo"]["adapter"]
    new_adapter.issues[0].labels = ["agent-ready", "demo", "keep"]
    try:
        await replacement.poll("demo", replacement.sources["demo"])
        await replacement.auto_approve()
        assert len(store.all("runs")) == 1
        assert store.consumed_tags("demo", "demo:1") == {"agent-ready"}
        run = store.get("runs", run["id"])
        run["tag_cleanup"]["next_retry_at"] = 0
        store.put("runs", run["id"], run)
        await automation.cleanup_tags(replacement)
        assert new_adapter.issues[0].labels == ["demo", "keep"]
        assert store.get("runs", run["id"])["final_message"] == "done"
        assert len(store.all("runs")) == 1
    finally:
        await replacement.close()
        store.close()


@pytest.mark.parametrize("status,started", [("interrupted", None), ("retrying", "2026-01-01")])
async def test_cleanup_leaves_queued_cancellation_and_internal_retry_tags(tmp_path, status, started):
    store, engine, adapter = await tagged(tmp_path)
    try:
        await engine.auto_approve()
        run = store.all("runs")[0]
        run.update(status=status, started_at=started)
        store.put("runs", run["id"], run)
        await automation.cleanup_tags(engine)
        assert "agent-ready" in adapter.issues[0].labels
        assert store.consumed_tags("demo", "demo:1")
    finally:
        await engine.close()
        store.close()


async def test_temporary_launch_failure_recovers_with_backoff_and_event_deduplication(tmp_path):
    store, engine, adapter = await tagged(tmp_path)
    try:
        original = adapter.fetch_issues_by_ids
        adapter.fetch_issues_by_ids = AsyncMock(
            side_effect=FactoryError("tracker_rate_limited", "Busy", retryable=True, retry_after=90)
        )
        await engine.auto_approve()
        item = store.get("issues", "demo:1")
        assert item["auto_launch_status"]["next_retry_at"] >= time.time() + 89
        await engine.auto_approve()
        adapter.fetch_issues_by_ids.assert_awaited_once()
        item["auto_launch_status"]["next_retry_at"] = 0
        store.put("issues", item["id"], item)
        await engine.auto_approve()
        assert len([e for e in store.events() if e["event"] == "auto_approve_failed"]) == 1
        item = store.get("issues", "demo:1")
        item["auto_launch_status"]["next_retry_at"] = 0
        store.put("issues", item["id"], item)
        adapter.fetch_issues_by_ids = original
        await engine.auto_approve()
        assert len(store.all("runs")) == 1
        assert "auto_launch_status" not in store.get("issues", "demo:1")
    finally:
        await engine.close()
        store.close()


async def test_queue_claim_and_run_rollback_together_and_survive_reopening(tmp_path):
    store, engine, _ = await tagged(tmp_path)
    await engine.auto_approve()
    first = store.all("runs")[0]
    item = store.get("issues", "demo:1")
    with pytest.raises(sqlite3.IntegrityError):
        store.queue_run(first | {"id": "duplicate"}, item | {"run_id": "duplicate"})
    assert store.get("runs", "duplicate") is None
    assert store.get("issues", "demo:1")["run_id"] == first["id"]
    await engine.close()
    store.close()
    reopened = Store(tmp_path)
    try:
        assert reopened.claimed_tags(first["id"]) == {"agent-ready"}
        assert reopened.get("runs", first["id"])["status"] == "queued"
    finally:
        reopened.close()


async def test_delayed_old_cleanup_cannot_remove_a_readded_tag_claimed_by_a_new_run(tmp_path):
    store, engine, adapter = await tagged(tmp_path)
    try:
        await engine.auto_approve()
        first = store.all("runs")[0]
        first.update(
            status="failed",
            started_at="2026-01-01",
            tag_cleanup={"status": "pending", "next_retry_at": time.time() + 300},
        )
        store.put("runs", first["id"], first)
        item = store.get("issues", "demo:1")
        item["status"] = "failed"
        store.put("issues", item["id"], item)
        adapter.issues[0].labels.remove("agent-ready")
        await engine.poll("demo", engine.sources["demo"])
        adapter.issues[0].labels.append("agent-ready")
        await engine.poll("demo", engine.sources["demo"])
        await engine.auto_approve()
        second = store.all("runs")[0]
        assert second["id"] != first["id"]
        first["tag_cleanup"]["next_retry_at"] = 0
        store.put("runs", first["id"], first)
        await automation.cleanup_tags(engine)
        assert "agent-ready" in adapter.issues[0].labels
        assert store.claimed_tags(second["id"]) == {"agent-ready"}
        assert store.get("runs", first["id"])["tag_cleanup"]["status"] == "removed"
    finally:
        await engine.close()
        store.close()


async def test_internal_correction_keeps_selected_profile_and_automatic_origin(tmp_path):
    store, engine, adapter = await tagged(tmp_path)
    try:
        engine.settings.profiles.append(AgentProfile(id="other"))
        engine.sources["demo"]["source"].auto_launch_rules = [
            AutoLaunchRule(tag="agent-ready", profile="other")
        ]
        await engine.auto_approve()
        run = store.all("runs")[0]
        run.update(status="failed", started_at="2026-01-01")
        store.put("runs", run["id"], run)
        item = store.get("issues", "demo:1")
        item["status"] = "failed"
        store.put("issues", item["id"], item)
        await automation.cleanup_tags(engine)
        correction = await engine.decide("demo:1", "correct", "Please fix")
        assert correction["profile_id"] == "other" and correction["auto_origin"]
        assert correction["workspace_key"] == run["workspace_key"]
        assert engine.run_profile(correction).id == "other"
    finally:
        await engine.close()
        store.close()


@pytest.mark.parametrize("guard", [True, False])
async def test_migrate_historical_ticket_to_workflow(tmp_path, guard):
    store, engine, adapter = await tagged(tmp_path)
    try:
        put_plan(store, adapter.issues[0], "draft")
        engine.settings.workflows_yaml = """
id: guarded
steps:
  gate: {type: approval, title: Confirmer, prompt: Relire}
  work: {type: command, command: [git, status], depends_on: [gate]}
"""
        if not guard:
            engine.settings.workflows_yaml = engine.settings.workflows_yaml.replace("[gate]", "[]")
        engine.sources["demo"]["source"].auto_launch_rules = [
            AutoLaunchRule(tag="agent-ready", profile="workflow:guarded")
        ]
        await engine.auto_approve()
        runs = store.all("runs")
        if guard:
            assert len(runs) == 1 and runs[0]["workflow_id"] == "guarded"
            assert engine.approval_matches(runs[0], adapter.issues[0])
        else:
            assert not runs
            assert (
                store.get("issues", "demo:1")["auto_launch_status"]["error"]["code"]
                == "auto_launch_migration"
            )
    finally:
        await engine.close()
        store.close()
