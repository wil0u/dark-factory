import httpx
import pytest
from conftest import TestSecrets, json_body, response

from dark_factory.config import TrackerConfig
from dark_factory.domain import FactoryError
from dark_factory.trackers import AzureAdapter, GitLabAdapter


def gitlab(handler):
    return GitLabAdapter(
        TrackerConfig(
            kind="gitlab",
            provider={
                "url": "https://gitlab.example",
                "project": "team/app",
                "board_id": 1,
                "token_ref": "keyring:test",
            },
            active_states=["opened"],
            terminal_states=["closed"],
        ),
        TestSecrets(),
        httpx.MockTransport(handler),
    )


def gl_issue(**changes):
    return {
        "id": 88,
        "iid": 4,
        "project_id": 7,
        "title": "Implement task",
        "state": "opened",
        "assignees": [{"id": 9}],
        "labels": ["Ready"],
        "web_url": "https://gitlab.example/team/app/-/issues/4",
        **changes,
    }


def gl_handler(request):
    path = request.url.path
    if path == "/api/v4/user":
        return response(request, {"id": 9, "name": "Ada"})
    if path.endswith("/boards/1"):
        return response(request, {"id": 1, "labels": [{"name": "Ready"}]})
    if path.endswith("/lists"):
        return response(request, [{"label": {"name": "Ready"}}])
    if path.endswith("/issues"):
        assert request.url.params["scope"] == "all"
        return response(request, [gl_issue()])
    raise AssertionError(str(request.url))


async def test_gitlab_identity_states_and_id_refresh():
    adapter = gitlab(gl_handler)
    values = await adapter.fetch_issues_by_states(["opened"])
    assert values[0].dispatchable and values[0].labels == ["ready"]
    assert values[0].assignee_id == "9"
    assert (await adapter.fetch_issues_by_ids([values[0].id])) == values
    assert await adapter.fetch_issues_by_ids([]) == []
    await adapter.close()


async def test_gitlab_never_treats_malformed_refresh_as_missing():
    def handler(request):
        if request.url.path.endswith("/issues"):
            return response(request, [gl_issue(title="")])
        return gl_handler(request)

    adapter = gitlab(handler)
    assert await adapter.fetch_issues_by_states(["opened"]) == []
    with pytest.raises(FactoryError) as error:
        await adapter.fetch_issues_by_ids([f"gl:{adapter.instance}:7:4"])
    assert error.value.code == "tracker_payload_error"
    await adapter.close()


async def test_gitlab_assignment_change_is_returned_as_unroutable():
    def handler(request):
        if request.url.path.endswith("/issues"):
            return response(request, [gl_issue(assignees=[{"id": 10}])])
        return gl_handler(request)

    adapter = gitlab(handler)
    values = await adapter.fetch_issues_by_ids([f"gl:{adapter.instance}:7:4"])
    assert len(values) == 1 and not values[0].dispatchable
    await adapter.close()


async def test_gitlab_unsupported_board_filter_fails_closed():
    def handler(request):
        if request.url.path.endswith("/boards/1"):
            return response(request, {"iteration_id": 4})
        return gl_handler(request)

    adapter = gitlab(handler)
    with pytest.raises(FactoryError) as error:
        await adapter.fetch_issues_by_states(["opened"])
    assert error.value.code == "unsupported_board_scope"
    await adapter.close()


async def test_rate_limit_has_retry_after_and_no_token_leak():
    adapter = gitlab(lambda r: response(r, {}, 429, {"Retry-After": "42"}))
    with pytest.raises(FactoryError) as error:
        await adapter.current_user()
    assert error.value.retry_after == 42
    assert "test-token" not in str(error.value.public())
    await adapter.close()


async def test_gitlab_pagination_is_atomic_on_later_error():
    def handler(request):
        if request.url.path.endswith("/issues"):
            if request.url.params["page"] == "1":
                return response(request, [gl_issue()], headers={"x-next-page": "2"})
            return response(request, {}, 503)
        return gl_handler(request)

    adapter = gitlab(handler)
    with pytest.raises(FactoryError):
        await adapter.fetch_issues_by_states(["opened"])
    await adapter.close()


@pytest.mark.parametrize("kind", ["User Story", "Bug"])
async def test_azure_board_scope_and_batch(kind):
    calls = []

    def handler(request):
        calls.append(request)
        path = request.url.path
        if path.endswith("connectionData"):
            return response(request, {"authorizedUser": {"id": "user-9", "providerDisplayName": "Ada"}})
        if path.endswith("teamfieldvalues"):
            return response(request, {"values": [{"value": "Project\\Team", "includeChildren": True}]})
        if path.endswith("/backlogs/Microsoft.RequirementCategory"):
            return response(request, {"workItemTypes": [{"name": "User Story"}]})
        if path.endswith("/boards/stories"):
            return response(
                request, {"name": "Stories", "fields": {"columnField": {"referenceName": "Board.Column"}}}
            )
        if path.endswith("/wiql"):
            assert "'User Story','Bug'" in json_body(request)["query"]
            assert "UNDER 'Project\\Team'" in json_body(request)["query"]
            return response(request, {"workItems": [{"id": 42}]})
        if path.endswith("/workitemsbatch"):
            assert len(json_body(request)["ids"]) <= 200
            return response(
                request,
                {
                    "value": [
                        {
                            "id": 42,
                            "fields": {
                                "System.TeamProject": "Project",
                                "System.AreaPath": "Project\\Team\\API",
                                "System.WorkItemType": kind,
                                "Microsoft.VSTS.TCM.ReproSteps": "Click here",
                                "System.Title": "A story",
                                "System.State": "Active",
                                "System.AssignedTo": {"id": "user-9"},
                                "System.Tags": "API; Ready",
                                "Board.Column": "Doing",
                                "System.CreatedDate": "bad-date",
                            },
                        }
                    ]
                },
            )
        raise AssertionError(path)

    cfg = TrackerConfig(
        kind="azure_devops",
        provider={
            "url": "https://dev.azure.com/org",
            "project": "Project",
            "team": "Team",
            "board_id": "stories",
            "backlog_id": "Microsoft.RequirementCategory",
            "token_ref": "$TEST",
            "active_columns": ["Doing"],
        },
        active_states=["Active"],
        terminal_states=["Closed"],
    )
    adapter = AzureAdapter(cfg, TestSecrets(), httpx.MockTransport(handler))
    values = await adapter.fetch_issues_by_states(["Active"])
    assert values[0].dispatchable
    assert values[0].created_at is None
    assert values[0].labels == ["api", "ready"]
    assert (await adapter.fetch_issues_by_ids([values[0].id])) == values
    assert values[0].description == ("Click here" if kind == "Bug" else None)
    assert adapter.new_item("New")[0] == "User Story"
    adapter.provider["include_bugs"] = False
    adapter.refresh_scope()
    assert bool(await adapter.fetch_issues_by_ids([values[0].id])) == (kind != "Bug")
    assert all(request.headers.get("authorization", "").startswith("Basic ") for request in calls)
    await adapter.close()


def github(handler, **provider):
    from dark_factory.trackers import GitHubAdapter

    return GitHubAdapter(
        TrackerConfig(
            kind="github",
            provider={"repository": "octo/app", "token_ref": "keyring:test", **provider},
            active_states=["open"],
            terminal_states=["closed"],
        ),
        TestSecrets(),
        httpx.MockTransport(handler),
    )


def gh_issue(**changes):
    return {
        "id": 501,
        "number": 4,
        "title": "Implement task",
        "body": "Details",
        "state": "open",
        "assignees": [{"id": 9, "login": "ada"}],
        "labels": [{"name": "Ready"}],
        "html_url": "https://github.com/octo/app/issues/4",
        **changes,
    }


def gh_handler(request):
    path = request.url.path
    assert request.url.host == "api.github.com"
    assert request.headers["authorization"] == "Bearer test-token-not-for-production"
    assert request.headers["x-github-api-version"] == "2022-11-28"
    if path == "/user":
        return response(request, {"id": 9, "login": "ada", "name": None})
    if path == "/repos/octo/app":
        return response(
            request, {"id": 77, "full_name": "octo/app", "html_url": "https://github.com/octo/app"}
        )
    if path == "/repos/octo/app/issues":
        assert request.url.params["state"] == "open"
        pr = gh_issue(number=5, pull_request={"url": "x"})
        return response(request, [gh_issue(), pr])
    if path == "/repos/octo/app/issues/4":
        return response(request, gh_issue())
    if path == "/repos/octo/app/issues/6":
        return response(request, {"message": "Not Found"}, 404)
    raise AssertionError(str(request.url))


async def test_github_issues_identity_and_id_refresh():
    adapter = github(gh_handler)
    values = await adapter.fetch_issues_by_states(["open"])
    assert [v.identifier for v in values] == [f"GH-{adapter.instance}-77-4"]  # pull request skipped
    issue = values[0]
    assert issue.dispatchable and issue.assignee_id == "9" and issue.labels == ["ready"]
    assert issue.board_url == "https://github.com/octo/app/issues"
    assert issue.native_ref == {"repository": "octo/app", "repository_id": "77", "number": "4"}
    assert await adapter.fetch_issues_by_ids([issue.id]) == values
    assert await adapter.fetch_issues_by_ids([f"gh:{adapter.instance}:77:6"]) == []  # deleted
    assert await adapter.fetch_issues_by_ids([f"gh:{adapter.instance}:12:4"]) == []  # other repository
    with pytest.raises(FactoryError) as error:
        await adapter.fetch_issues_by_ids(["gh:other:77:4"])
    assert error.value.code == "invalid_issue_id"
    assert await adapter.current_user() == {"id": "9", "name": "ada"}
    assert await adapter.boards() == [{"id": "77", "name": "octo/app (issues)"}]
    await adapter.close()


async def test_github_unassigned_or_unlabelled_issue_is_not_dispatchable():
    def handler(request):
        if request.url.path == "/repos/octo/app/issues":
            return response(
                request,
                [gh_issue(), gh_issue(number=7, assignees=[{"id": 10}]), gh_issue(number=8, labels=[])],
            )
        return gh_handler(request)

    adapter = github(handler, active_labels=["ready"])
    values = {v.native_ref["number"]: v.dispatchable for v in await adapter.fetch_issues_by_states(["open"])}
    assert values == {"4": True, "7": False, "8": False}
    await adapter.close()


async def test_github_pagination_follows_link_header_on_same_host_only():
    def handler(request):
        if request.url.path == "/repos/octo/app/issues":
            nxt = '<https://api.github.com/repositories/77/issues?state=open&page=2>; rel="next"'
            return response(request, [gh_issue()], headers={"link": nxt})
        if request.url.path == "/repositories/77/issues":
            assert request.url.params["page"] == "2"
            return response(request, [gh_issue(number=9)])
        return gh_handler(request)

    adapter = github(handler)
    assert [v.native_ref["number"] for v in await adapter.fetch_issues_by_states(["open"])] == ["4", "9"]
    await adapter.close()

    def evil(request):
        if request.url.path == "/repos/octo/app/issues":
            return response(request, [gh_issue()], headers={"link": '<https://evil.example/x>; rel="next"'})
        return gh_handler(request)

    adapter = github(evil)
    with pytest.raises(FactoryError) as error:
        await adapter.fetch_issues_by_states(["open"])
    assert error.value.code == "tracker_pagination_error"
    await adapter.close()


async def test_github_rate_limit_403_and_config_errors():
    headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "0"}
    adapter = github(lambda r: response(r, {}, 403, headers))
    with pytest.raises(FactoryError) as error:
        await adapter.current_user()
    assert error.value.code == "tracker_rate_limited" and error.value.retry_after == 1
    await adapter.close()

    adapter = github(lambda r: response(r, {}, 403))
    with pytest.raises(FactoryError) as error:
        await adapter.current_user()
    assert error.value.code == "tracker_auth_error"
    await adapter.close()

    adapter = github(gh_handler)
    with pytest.raises(FactoryError) as error:
        await adapter.fetch_issues_by_states(["opened"])
    assert error.value.code == "tracker_config_error"
    await adapter.close()

    with pytest.raises(FactoryError):
        github(gh_handler, repository="octo")
