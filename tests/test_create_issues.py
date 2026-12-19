"""Lot 2: tickets created from the interface, on the operator's explicit action."""

import httpx
import pytest
from conftest import TestSecrets, json_body, response
from fastapi.testclient import TestClient
from test_demo_api import wait_for
from test_sources import TOKEN, Vault, draft, repo  # noqa: F401  (repo is a fixture)
from test_trackers import gh_handler, gh_issue, github, gitlab, gl_handler, gl_issue

from dark_factory import orchestrator, sources
from dark_factory.api import create_app
from dark_factory.config import TrackerConfig
from dark_factory.domain import FactoryError
from dark_factory.trackers import AzureAdapter, build_tracker, write_checks


def created_github(calls, **changes):
    def handler(request):
        if request.method == "POST" and request.url.path == "/repos/octo/app/issues":
            calls.append(json_body(request))
            body = json_body(request)
            if "title" not in body:
                return response(request, {"message": "Validation Failed"}, 422)
            labels = [{"name": name} for name in body["labels"]]
            return response(request, gh_issue(number=12, title=body["title"], labels=labels, **changes), 201)
        return gh_handler(request)

    return handler


async def test_github_creates_an_assigned_issue_with_an_active_label():
    calls = []
    adapter = github(created_github(calls), active_labels=["dark-factory", "ready"])
    issue = await adapter.create_issue("New task", "Some *Markdown*", ["bug", "Bug", " "])
    assert calls == [
        {
            "title": "New task",
            "body": "Some *Markdown*",
            "labels": ["bug", "dark-factory"],
            "assignees": ["ada"],
        }
    ]
    assert issue.id == f"gh:{adapter.instance}:77:12" and issue.dispatchable
    assert issue.labels == ["bug", "dark-factory"]

    calls.clear()
    await adapter.create_issue("Other", "", ["Ready"])  # Already launchable: nothing added.
    assert calls[0]["labels"] == ["Ready"]
    await adapter.close()


async def test_github_write_refusals_name_the_missing_permission():
    def denied(request):
        if request.method == "POST":
            return response(request, {"message": "Resource not accessible"}, 403)
        return gh_handler(request)

    adapter = github(denied)
    with pytest.raises(FactoryError) as error:
        await adapter.create_issue("Task", "", [])
    assert error.value.code == "tracker_write_denied" and "Issues read and write" in error.value.message
    assert (await adapter.check_write())["ready"] is False
    await adapter.close()

    def invalid(request):
        if request.method == "POST":
            return response(request, {"message": "Validation Failed"}, 422)
        return gh_handler(request)

    adapter = github(invalid)
    with pytest.raises(FactoryError) as error:
        await adapter.create_issue("Task", "", [])
    assert error.value.code == "issue_create_error"
    await adapter.close()


async def test_github_write_check_creates_nothing_and_flags_read_only_access():
    calls = []
    adapter = github(created_github(calls))
    assert await adapter.check_write() == {"ready": True, "message": "Issues can be created"}
    assert calls == [{}]  # Refused for its missing title: no issue exists.
    await adapter.close()

    def read_only(request):
        if request.url.path == "/repos/octo/app":
            return response(
                request,
                {
                    "id": 77,
                    "full_name": "octo/app",
                    "html_url": "https://github.com/octo/app",
                    "permissions": {"admin": False, "push": False, "triage": False, "pull": True},
                },
            )
        return created_github([])(request)

    adapter = github(read_only)
    result = await adapter.check_write()
    assert result["ready"] is False and "drop the labels" in result["message"]
    await adapter.close()


async def test_gitlab_creates_the_issue_inside_the_board_scope():
    calls = []

    def handler(request):
        path = request.url.path
        if path.endswith("/boards/1"):
            return response(
                request, {"id": 1, "labels": [{"name": "Team"}], "milestone": {"id": 5, "title": "M1"}}
            )
        if request.method == "POST" and path.endswith("/issues"):
            calls.append(json_body(request))
            body = json_body(request)
            labels = body["labels"].split(",")
            return response(request, gl_issue(iid=8, labels=labels, milestone={"id": 5}), 201)
        if path == "/api/v4/personal_access_tokens/self":
            return response(request, {"scopes": ["read_api", "read_user"]})
        return gl_handler(request)

    adapter = gitlab(handler)
    adapter.provider["active_columns"] = ["Ready"]
    issue = await adapter.create_issue("Task", "Body", ["bug"])
    assert calls == [
        {
            "title": "Task",
            "description": "Body",
            "labels": "bug,Team,Ready",
            "assignee_ids": [9],
            "milestone_id": 5,
        }
    ]
    assert issue.dispatchable and issue.id == f"gl:{adapter.instance}:7:8"
    result = await adapter.check_write()
    assert result["ready"] is False and "api scope" in result["message"]
    await adapter.close()


def azure(handler, **provider):
    return AzureAdapter(
        TrackerConfig(
            kind="azure_devops",
            provider={
                "url": "https://dev.azure.com/org",
                "project": "Project",
                "team": "Team",
                "board_id": "stories",
                "backlog_id": "Microsoft.RequirementCategory",
                "token_ref": "$TEST",
                **provider,
            },
            active_states=["New"],
            terminal_states=["Closed"],
        ),
        TestSecrets(),
        httpx.MockTransport(handler),
    )


def azure_handler(calls):
    def handler(request):
        path = request.url.path
        if path.endswith("connectionData"):
            return response(
                request,
                {
                    "authorizedUser": {
                        "id": "user-9",
                        "providerDisplayName": "Ada",
                        "properties": {"Account": {"$value": "ada@example.com"}},
                    }
                },
            )
        if path.endswith("teamfieldvalues"):
            return response(
                request,
                {
                    "defaultValue": "Project\\Team",
                    "values": [{"value": "Project\\Team", "includeChildren": True}],
                },
            )
        if path.endswith("/backlogs/Microsoft.RequirementCategory"):
            return response(request, {"workItemTypes": [{"name": "User Story"}, {"name": "Bug"}]})
        if path.endswith("/boards/stories"):
            return response(request, {"name": "Stories", "fields": {}})
        if "/_apis/wit/workitems/" in path:
            calls.append(request)
            fields = {op["path"].removeprefix("/fields/"): op["value"] for op in json_body(request)}
            return response(
                request,
                {
                    "id": 51,
                    "rev": 1,
                    "fields": {
                        **fields,
                        "System.TeamProject": "Project",
                        "System.WorkItemType": "User Story",
                        "System.State": "New",
                        "System.AssignedTo": {"id": "user-9"},
                    },
                },
            )
        raise AssertionError(path)

    return handler


async def test_azure_creates_a_work_item_with_json_patch():
    calls = []
    adapter = azure(azure_handler(calls), iteration_path="Project\\Sprint 1")
    issue = await adapter.create_issue("Task", "<b>a</b>\nb", ["api", "ready"])
    request = calls[0]
    assert request.url.raw_path.split(b"?")[0] == b"/org/Project/_apis/wit/workitems/$User%20Story"
    assert request.headers["content-type"] == "application/json-patch+json"
    fields = {op["path"]: op["value"] for op in json_body(request)}
    assert fields == {
        "/fields/System.Title": "Task",
        "/fields/System.AreaPath": "Project\\Team",
        "/fields/System.Description": "&lt;b&gt;a&lt;/b&gt;<br>b",
        "/fields/System.IterationPath": "Project\\Sprint 1",
        "/fields/System.Tags": "api; ready",
        "/fields/System.AssignedTo": "ada@example.com",
    }
    assert issue.id == f"ado:{adapter.instance}:51" and issue.dispatchable

    calls.clear()
    result = await adapter.check_write()
    assert result == {"ready": True, "message": "Work items (User Story) can be created"}
    assert calls[0].url.params["validateOnly"] == "true"
    await adapter.close()


async def test_azure_type_and_area_come_from_the_source():
    calls = []
    adapter = azure(azure_handler(calls), work_item_type="Bug", area_path="Project\\Team\\API")
    await adapter.create_issue("Task", "", [])
    assert calls[0].url.path.endswith("/workitems/$Bug")
    assert {"op": "add", "path": "/fields/System.AreaPath", "value": "Project\\Team\\API"} in json_body(
        calls[0]
    )
    await adapter.close()


async def test_write_checks_never_block_and_hide_unexpected_errors():
    class Broken:
        async def check_write(self):
            raise RuntimeError("secret detail")

    class ReadOnly:
        pass

    checks = await write_checks({"a": Broken(), "b": ReadOnly()})
    assert checks == [
        {
            "name": "a · ticket creation",
            "optional": True,
            "ready": False,
            "message": "Check failed (RuntimeError)",
        }
    ]


def test_demo_ticket_is_created_listed_and_launched(tmp_path):
    with TestClient(
        create_app(tmp_path, demo=True, token=TOKEN), headers={"Authorization": f"Bearer {TOKEN}"}
    ) as client:
        wait_for(client, lambda: client.get("/api/v1/issues").json())
        state = client.get("/api/v1/state").json()
        assert [(s["id"], s["can_create"]) for s in state["sources"]] == [("demo", True)]

        bad = client.post("/api/v1/sources/demo/issues", json={"title": "  "})
        assert bad.status_code == 422
        missing = client.post("/api/v1/sources/nope/issues", json={"title": "x"})
        assert missing.status_code == 404

        created = client.post(
            "/api/v1/sources/demo/issues",
            json={"title": " Nouvelle tâche ", "description": "# Détail", "labels": ["ui"]},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["run"] is None and body["warning"] is None
        ticket = body["ticket"]
        assert ticket["issue"]["title"] == "Nouvelle tâche" and ticket["status"] == "detected"
        assert ticket["issue"]["labels"] == ["demo", "ui"]
        assert ticket["id"] in [x["id"] for x in client.get("/api/v1/issues").json()]

        launched = client.post("/api/v1/sources/demo/issues", json={"title": "À lancer", "launch": True})
        assert launched.status_code == 201, launched.text
        run = launched.json()["run"]
        assert run["status"] == "queued" and run["issue_id"] == launched.json()["ticket"]["id"]


def test_a_ticket_the_token_cannot_assign_is_created_with_a_warning(tmp_path, repo, monkeypatch):  # noqa: F811
    calls = []
    handler = created_github(calls, assignees=[])

    def fake(config, secrets, **kwargs):
        return build_tracker(config, secrets, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(sources, "build_tracker", fake)
    monkeypatch.setattr(orchestrator, "build_tracker", fake)
    with TestClient(
        create_app(tmp_path / "data", token=TOKEN, start_loop=False),
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        client.app.state.orchestrator.secrets = Vault()
        assert client.post("/api/v1/sources", json=draft(repo)).status_code == 200
        result = client.post("/api/v1/sources/app/issues", json={"title": "Task", "launch": True})
        assert result.status_code == 201, result.text
        body = result.json()
        assert body["run"] is None and "not assigned to you" in body["warning"]
        assert calls[-1]["assignees"] == ["ada"]


def test_creating_issue_with_auto_approve_label_queues_auto_run(tmp_path):
    with TestClient(
        create_app(tmp_path, demo=True, token=TOKEN, start_loop=False),
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        settings = client.get("/api/v1/settings").json()
        settings["sources"][0]["auto_approve_labels"] = ["agent-ready"]
        assert client.put("/api/v1/settings", json=settings).status_code == 200

        created = client.post(
            "/api/v1/sources/demo/issues",
            json={"title": "Auto ticket", "labels": ["Agent-Ready"], "launch": False},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["warning"] is None
        assert body["run"] is not None
        assert body["run"]["status"] == "queued"
        assert body["run"]["trigger"] == "auto"
        assert body["run"]["trigger_label"] == "agent-ready"
        assert body["ticket"]["status"] == "queued"
