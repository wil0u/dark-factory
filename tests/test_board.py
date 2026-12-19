import httpx
import pytest
from conftest import json_body, response
from fastapi.testclient import TestClient
from test_create_issues import azure, azure_handler
from test_sources import TOKEN, Vault, draft, repo  # noqa: F401
from test_trackers import gh_handler, gh_issue, github, gitlab, gl_handler, gl_issue

from dark_factory import orchestrator, sources
from dark_factory.api import create_app
from dark_factory.domain import FactoryError
from dark_factory.trackers import build_tracker


def test_board_previews_are_transient_and_assignment_is_explicit(tmp_path, repo, monkeypatch):  # noqa: F811
    available = gh_issue(number=7, assignees=[])
    taken = gh_issue(number=8, assignees=[{"id": 10}])
    writes = []

    def handler(request):
        path = request.url.path
        if path.endswith("/issues"):
            return response(request, [gh_issue(), available, taken])
        if path.endswith("/issues/7"):
            return response(request, available)
        if path.endswith("/issues/7/assignees"):
            assert request.method == "POST"
            writes.append(json_body(request))
            return response(request, gh_issue(number=7), 201)
        return gh_handler(request)

    def fake(config, secrets, **kwargs):
        return build_tracker(config, secrets, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(sources, "build_tracker", fake)
    monkeypatch.setattr(orchestrator, "build_tracker", fake)
    with TestClient(
        create_app(tmp_path / "data", token=TOKEN, start_loop=False),
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        engine = client.app.state.orchestrator
        engine.secrets = Vault()
        assert client.post("/api/v1/sources", json=draft(repo)).status_code == 200
        client.portal.call(engine.tick)
        assert len(client.get("/api/v1/issues").json()) == len(engine.store.all("issues")) == 1
        extra = client.get("/api/v1/board/others").json()
        assert [x["assignment"] for x in extra] == ["unassigned", "other"]
        assert all(not x["eligible"] and not x["run_id"] for x in extra)
        free, other = (x["id"] for x in extra)
        assert client.post(f"/api/v1/issues/{free}/decision", json={"action": "approve"}).status_code == 404
        assert client.post(f"/api/v1/sources/app/issues/{other}/assign").status_code == 409
        route = f"/api/v1/sources/app/issues/{free}/assign"
        available["assignees"] = [{"id": 10}]
        assert client.post(route).status_code == 409
        available.update(assignees=[], state="closed")
        assert client.post(route).status_code == 409
        assert not writes
        available["state"] = "open"
        assigned = client.post(route)
        assert assigned.status_code == 200, assigned.text
        assert assigned.json()["eligible"] and assigned.json()["id"] == free
        assert client.post(route).status_code == 404
        assert writes == [{"assignees": ["ada"]}]
        assert len(client.get("/api/v1/issues").json()) == 2
        assert [x["id"] for x in client.get("/api/v1/board/others").json()] == [other]
        assert client.get("/api/v1/runs").json() == []


@pytest.mark.parametrize("status", [201, 403])
async def test_assignment_requires_tracker_confirmation(status):
    def handler(request):
        if request.method == "POST":
            return response(request, gh_issue(assignees=[]), status)
        return gh_handler(request)

    adapter = github(handler)
    await adapter.scope()
    with pytest.raises(FactoryError) as error:
        await adapter.assign_to_me(adapter.to_issue(gh_issue(assignees=[])))
    assert error.value.code == ("tracker_write_denied" if status == 403 else "assignment_failed")
    await adapter.close()


@pytest.mark.parametrize("refused", [False, True])
async def test_gitlab_appends_without_replacing_concurrent_assignments(refused):
    writes = []

    def handler(request):
        if request.url.path == "/api/v4/user":
            return response(request, {"id": 9, "username": "ada"})
        if request.url.path == "/api/graphql":
            assert request.method == "POST"
            writes.append(json_body(request)["variables"]["input"])
            errors = ["denied"] if refused else []
            return response(request, {"data": {"issueSetAssignees": {"errors": errors}}})
        if request.url.path.endswith("/issues"):
            return response(request, [gl_issue(assignees=[{"id": 10}, {"id": 9}])])
        return gl_handler(request)

    adapter = gitlab(handler)
    await adapter.scope()
    issue = adapter.to_issue(gl_issue(assignees=[]))
    assert issue.unassigned and not issue.dispatchable
    if refused:
        with pytest.raises(FactoryError, match="GitLab refused"):
            await adapter.assign_to_me(issue)
    else:
        assert (await adapter.assign_to_me(issue)).dispatchable
    assert writes == [
        {"projectPath": "team/app", "iid": "4", "assigneeUsernames": ["ada"], "operationMode": "APPEND"}
    ]
    await adapter.close()


async def test_azure_assignment_tests_the_revision_and_uses_the_token_identity():
    calls = []
    fields = {
        "System.TeamProject": "Project",
        "System.WorkItemType": "User Story",
        "System.AreaPath": "Project\\Team",
        "System.Title": "Task",
        "System.State": "New",
    }

    def handler(request):
        if request.method == "PATCH":
            calls.append(request)
            updated = {**fields, "System.AssignedTo": {"id": "USER-9"}}
            return response(request, {"id": 51, "rev": 2, "fields": updated})
        return azure_handler(calls)(request)

    adapter = azure(handler)
    await adapter.scope()
    issue = adapter.to_issue({"id": 51, "rev": 1, "fields": fields})
    assert issue.unassigned and issue.assignee_id is None
    assert (await adapter.assign_to_me(issue)).dispatchable
    assert calls[0].method == "PATCH" and calls[0].url.path.endswith("/workitems/51")
    assert json_body(calls[0]) == [
        {"op": "test", "path": "/rev", "value": 1},
        {"op": "add", "path": "/fields/System.AssignedTo", "value": "ada@example.com"},
    ]
    await adapter.close()
