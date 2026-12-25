import httpx
import pytest
from conftest import TestSecrets, json_body, response
from test_trackers import gh_handler, gh_issue, github, gitlab, gl_handler, gl_issue

from dark_factory.config import TrackerConfig
from dark_factory.domain import FactoryError
from dark_factory.trackers import AzureAdapter


async def test_github_removes_individual_case_preserved_names_and_keeps_other_labels():
    labels = ["Agent Ready/Claude", "Keep", "Concurrent"]
    deleted = []

    def handler(request):
        path = request.url.path
        if path == "/repos/octo/app/issues/4/labels":
            assert request.method == "GET"
            return response(request, [{"name": label} for label in labels])
        if request.method == "DELETE":
            assert request.url.raw_path == b"/repos/octo/app/issues/4/labels/Agent%20Ready%2FClaude"
            labels.remove("Agent Ready/Claude")
            deleted.append(path)
            return response(request, [{"name": label} for label in labels])
        if path == "/repos/octo/app/issues/4":
            return response(request, gh_issue(labels=[{"name": label} for label in labels]))
        return gh_handler(request)

    adapter = github(handler)
    try:
        issue = (await adapter.fetch_issues_by_states(["open"]))[0]
        await adapter.remove_labels(issue, ["agent ready/claude"])
        assert labels == ["Keep", "Concurrent"] and len(deleted) == 1
        await adapter.remove_labels(issue, ["agent ready/claude"])
        assert len(deleted) == 1
    finally:
        await adapter.close()


async def test_gitlab_uses_remove_labels_instead_of_replacing_the_label_list():
    writes = []

    def handler(request):
        if request.url.path.endswith("/issues/4"):
            if request.method == "PUT":
                writes.append(json_body(request))
                return response(request, gl_issue(labels=["Ready", "Keep", "Concurrent"]))
            return response(request, gl_issue(labels=["Ready", "Agent-Ready", "Keep", "Concurrent"]))
        return gl_handler(request)

    adapter = gitlab(handler)
    try:
        issue = (await adapter.fetch_issues_by_states(["opened"]))[0]
        await adapter.remove_labels(issue, ["agent-ready"])
        assert writes == [{"remove_labels": "Agent-Ready"}]
        foreign = issue.model_copy(update={"id": f"gl:{adapter.instance}:999:4"})
        with pytest.raises(FactoryError):
            await adapter.remove_labels(foreign, ["agent-ready"])
        assert len(writes) == 1
    finally:
        await adapter.close()


@pytest.mark.parametrize("scenario", ["last", "denied", "conflict", "repeated"])
async def test_azure_revision_test_and_tag_cleanup(scenario):
    conflicts = 3 if scenario == "repeated" else 1
    item = {
        "id": 42,
        "rev": 1,
        "fields": {
            "System.TeamProject": "Project",
            "System.AreaPath": "Project",
            "System.WorkItemType": "Task",
            "System.Title": "Task",
            "System.State": "Active",
            "System.AssignedTo": {"id": "user"},
            "System.Tags": "Claude" if scenario == "last" else "Claude; Keep",
        },
    }
    patches = []

    def handler(request):
        if request.url.path.endswith("/workitemsbatch"):
            return response(request, {"value": [item]})
        if request.url.path.endswith("/workitems/42"):
            if request.method == "PATCH":
                patch = json_body(request)
                patches.append(patch)
                assert patch[0] == {"op": "test", "path": "/rev", "value": item["rev"]}
                if scenario == "denied":
                    return response(request, {}, 403)
                if scenario == "last":
                    assert patch[1] == {"op": "remove", "path": "/fields/System.Tags"}
                    del item["fields"]["System.Tags"]
                    return response(request, item)
                if len(patches) <= conflicts:
                    item["rev"] += 1
                    item["fields"]["System.Tags"] = "Claude; Keep; Concurrent"
                    return response(request, {}, 409)
                item["fields"]["System.Tags"] = patch[1]["value"]
            return response(request, item)
        raise AssertionError(str(request.url))

    adapter = AzureAdapter(
        TrackerConfig(
            kind="azure_devops",
            provider={
                "url": "https://dev.azure.com/org",
                "project": "Project",
                "team": "Team",
                "board_id": "board",
                "backlog_id": "backlog",
                "token_ref": "$TEST",
            },
            active_states=["Active"],
            terminal_states=[],
        ),
        TestSecrets(),
        httpx.MockTransport(handler),
    )
    adapter._scope = {"types": ["Task"], "areas": [{"value": "Project"}], "column": None, "board": {}}
    adapter._user = {"id": "user"}
    try:
        issue = (await adapter.fetch_issues_by_ids([f"ado:{adapter.instance}:42"]))[0]
        if scenario == "denied":
            with pytest.raises(FactoryError, match="vso.work_write") as error:
                await adapter.remove_labels(issue, ["claude"])
            assert error.value.code == "tracker_write_denied" and len(patches) == 1
        elif scenario == "last":
            await adapter.remove_labels(issue, ["claude"])
            await adapter.remove_labels(issue, ["claude"])
            assert "System.Tags" not in item["fields"] and len(patches) == 1
        elif conflicts == 3:
            with pytest.raises(FactoryError) as error:
                await adapter.remove_labels(issue, ["claude"])
            assert error.value.retryable and error.value.code == "tag_revision_conflict"
            assert len(patches) == 3
        else:
            await adapter.remove_labels(issue, ["claude"])
            assert item["fields"]["System.Tags"] == "Keep; Concurrent" and len(patches) == 2
    finally:
        await adapter.close()


async def test_github_denied_cleanup_reports_permission_without_mutating_other_labels():
    def handler(request):
        if request.method == "DELETE":
            return response(request, {}, 403)
        if request.url.path.endswith("/labels"):
            return response(request, [{"name": "Claude"}, {"name": "Keep"}])
        return gh_handler(request)

    adapter = github(handler)
    try:
        issue = (await adapter.fetch_issues_by_states(["open"]))[0]
        with pytest.raises(FactoryError) as error:
            await adapter.remove_labels(issue, ["claude"])
        assert error.value.code == "tracker_write_denied"
    finally:
        await adapter.close()
