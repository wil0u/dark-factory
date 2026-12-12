"""The orchestrator must not decode or rewrite the whole run history (issue #4, points 3a and 3b)."""

import asyncio
import time

import pytest

from dark_factory.orchestrator import Orchestrator
from dark_factory.store import RUN_EVENT_LIMIT, Store

HISTORY = 500


def run(key, index, status, **extra):
    return {
        "id": key,
        "issue_id": f"demo:{index % 50}",
        "workspace_key": f"WS-{index % 20}",
        "status": status,
        "due_at": 0,
        "tokens": {"input_tokens": 3, "output_tokens": 2, "total_tokens": 5},
        **extra,
    }


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path)
    for index in range(HISTORY):
        store.put("runs", f"run-{index}", run(f"run-{index}", index, "completed"))
    store.put("runs", "retry-due", run("retry-due", HISTORY, "retrying", tokens=None))
    store.put("runs", "queued-later", run("queued-later", HISTORY + 1, "queued", due_at=time.time() + 3600))
    store.put("runs", "live", run("live", HISTORY + 2, "running"))
    store.put("issues", "demo:0", {"id": "demo:0", "issue": {"identifier": "DEMO-0"}})  # ranked by dispatch
    yield store
    store.close()


@pytest.fixture
def decoded(store, monkeypatch):
    """Forbid full scans of the runs table and count the runs actually decoded."""
    rows = []
    find, scan = store.find, store.all

    def counted_find(*args):
        found = find(*args)
        rows.extend(found)
        return found

    def no_full_scan(table):
        assert table != "runs", "full scan of the runs table"
        return scan(table)

    monkeypatch.setattr(store, "find", counted_find)
    monkeypatch.setattr(store, "all", no_full_scan)
    return rows


class Backend:
    mode = "demo"


def test_find_returns_matching_rows_most_recent_first(store):
    assert [r["id"] for r in store.find("runs", "status", {"queued", "retrying"})] == [
        "queued-later",
        "retry-due",
    ]
    assert {r["issue_id"] for r in store.find("runs", "issue_id", ["demo:7"])} == {"demo:7"}
    assert len(store.find("runs", "issue_id", ["demo:7"])) == HISTORY // 50
    assert len(store.find("runs", "workspace_key", ["WS-3"])) == HISTORY // 20
    assert [r["id"] for r in store.find("runs", "id", ["live", "missing"])] == ["live"]
    assert store.find("runs", "status", []) == []


def test_find_rejects_unindexed_fields(store):
    with pytest.raises(AssertionError):
        store.find("runs", "final_message", ["x"])
    with pytest.raises(AssertionError):
        store.find("issues", "status", ["x"])


@pytest.mark.parametrize("field", ["status", "issue_id", "workspace_key", "id"])
def test_lookups_use_an_index(store, field):
    column = "id" if field == "id" else f"json_extract(value, '$.{field}')"
    plan = store.db.execute(f"EXPLAIN QUERY PLAN SELECT value FROM runs WHERE {column} IN (?)", ["x"])
    assert "USING INDEX" in " ".join(row[3] for row in plan)


def test_token_totals_match_a_python_sum(store):
    expected = {"input_tokens": 3, "output_tokens": 2, "total_tokens": 5}
    expected = {key: value * (HISTORY + 2) for key, value in expected.items()}  # retry-due has no tokens
    assert store.token_totals() == expected
    assert Store(store.directory / "empty").token_totals() == dict.fromkeys(expected, 0)


def test_state_and_dispatch_only_decode_active_runs(store, decoded):
    engine = Orchestrator(store, demo=True, backend=Backend())
    engine.running = {"live": None}

    snapshot = engine.state()
    assert snapshot["counts"]["retrying"] == 1
    assert [r["id"] for r in snapshot["retrying"]] == ["retry-due"]
    assert [r["id"] for r in snapshot["running"]] == ["live"]
    assert snapshot["agent_totals"]["total_tokens"] == 5 * (HISTORY + 2)

    engine.settings.max_concurrent_agents = 1  # "live" already fills the only slot
    asyncio.run(engine.dispatch())

    assert {r["id"] for r in decoded} == {"retry-due", "queued-later", "live"}
    assert len(decoded) < 10


# Point 3b: run activity lives in its own table instead of inside each run.


def test_run_events_keep_the_last_entries_of_each_run_only(tmp_path):
    store = Store(tmp_path)
    for index in range(RUN_EVENT_LIMIT + 40):
        store.add_run_event("a", {"event": "agent_update", "index": index})
    store.add_run_event("b", {"event": "session_started"})

    events = store.run_events("a")
    assert len(events) == RUN_EVENT_LIMIT
    assert [e["index"] for e in events] == list(range(40, RUN_EVENT_LIMIT + 40))
    assert all(e["at"] for e in events)
    assert [e["event"] for e in store.run_events("b")] == ["session_started"]
    store.close()


def test_run_with_events_serves_new_and_legacy_runs(tmp_path):
    store = Store(tmp_path)
    store.put("runs", "new", {"id": "new", "status": "running"})
    store.add_run_event("new", {"event": "preparing_workspace"})
    store.add_run_event("new", {"event": "session_started", "session_id": "s"})
    legacy = [{"at": "2026-01-01T00:00:00+00:00", "event": "turn_completed"}]
    store.put("runs", "legacy", {"id": "legacy", "status": "completed", "events": legacy})

    new = store.run_with_events("new")
    assert [e["event"] for e in new["events"]] == ["preparing_workspace", "session_started"]
    assert "events" not in store.get("runs", "new")
    assert store.run_with_events("legacy")["events"] == legacy
    assert store.run_with_events("missing") is None
    store.close()


def test_stored_run_stays_small_however_long_the_activity(tmp_path):
    store = Store(tmp_path)
    store.put("runs", "r", {"id": "r", "status": "running"})
    for _ in range(RUN_EVENT_LIMIT):
        store.add_run_event("r", {"event": "agent_update", "data": {"text": "x" * 200}})
    (size,) = store.db.execute("SELECT length(value) FROM runs WHERE id='r'").fetchone()
    assert size < 100
    store.close()
