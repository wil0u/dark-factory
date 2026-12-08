import os
from pathlib import Path

import pytest

from dark_factory.config import Workflow
from dark_factory.secrets import Secrets
from dark_factory.trackers import build_tracker


@pytest.mark.integration
@pytest.mark.skipif(
    not os.environ.get("DF_LIVE_WORKFLOW"), reason="Set DF_LIVE_WORKFLOW and provider credentials"
)
async def test_live_tracker_read_only():
    workflow = Workflow(Path(os.environ["DF_LIVE_WORKFLOW"]))
    assert workflow.config.tracker.kind != "demo"
    adapter = build_tracker(workflow.config.tracker, Secrets())
    try:
        assert (await adapter.current_user())["id"]
        assert isinstance(await adapter.boards(), list)
        candidates = await adapter.fetch_issues_by_states(workflow.config.tracker.active_states)
        if candidates:
            refreshed = await adapter.fetch_issues_by_ids([candidates[0].id])
            assert all(value.id == candidates[0].id for value in refreshed)
    finally:
        await adapter.close()
