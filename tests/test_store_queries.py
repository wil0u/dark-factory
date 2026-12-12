"""The orchestrator's hot paths must not decode the whole run history (issue #4, point 3a)."""

import asyncio
import time

import pytest

from dark_factory.orchestrator import Orchestrator
from dark_factory.store import Store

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
