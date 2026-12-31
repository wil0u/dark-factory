import pytest
from conftest import json_body, response
from test_create_issues import azure, azure_handler
from test_trackers import gh_handler, github, gitlab, gl_handler

from dark_factory.domain import FactoryError, Issue


def ticket(**native_ref):
    return Issue(
        id="x",
        identifier="X-1",
        title="Task",
        state="open",
        dispatchable=True,
        url="https://tracker.example/issues/4",
        native_ref=native_ref,
    )


async def test_github_and_gitlab_post_the_comment_on_the_issue():
    calls = []

    def gh(request):
        if request.method == "POST":
            calls.append((request.url.path, json_body(request)))
            return response(request, {"id": 1, "html_url": "https://github.com/octo/app/issues/4#c1"}, 201)
        return gh_handler(request)

    adapter = github(gh)
    posted = await adapter.add_comment(ticket(number="4"), "# Plan")
    assert calls == [("/repos/octo/app/issues/4/comments", {"body": "# Plan"})]
    assert posted == {"url": "https://github.com/octo/app/issues/4#c1"}
    await adapter.close()

    calls.clear()

    def gl(request):
        if request.method == "POST":
            calls.append((request.url.path, json_body(request)))
            return response(request, {"id": 31}, 201)
        return gl_handler(request)

    adapter = gitlab(gl)
    posted = await adapter.add_comment(ticket(project_id="7", iid="4"), "# Plan")
    assert calls == [("/api/v4/projects/7/issues/4/notes", {"body": "# Plan"})]
    assert posted == {"url": "https://tracker.example/issues/4#note_31"}
    await adapter.close()


async def test_azure_comment_is_escaped_html_and_refusals_name_the_permission():
    calls = []

    def ado(request):
        if request.url.path.endswith("/comments"):
            calls.append(request)
            return response(request, {"id": 3}, 200)
        return azure_handler([])(request)

    adapter = azure(ado)
    await adapter.add_comment(ticket(work_item_id="51"), "<b>x</b>\ny")
    [request] = calls
    assert request.url.params["api-version"] == "7.1-preview.4"
    assert request.url.path == "/org/Project/_apis/wit/workItems/51/comments"
    assert json_body(request) == {"text": "&lt;b&gt;x&lt;/b&gt;<br>y"}
    await adapter.close()

    def denied(request):
        if request.method == "POST":
            return response(request, {"message": "Resource not accessible"}, 403)
        return gh_handler(request)

    adapter = github(denied)
    with pytest.raises(FactoryError) as error:
        await adapter.add_comment(ticket(number="4"), "Plan")
    assert error.value.code == "tracker_write_denied" and "cannot comment" in error.value.message
    await adapter.close()

    def refused(request):
        if request.method == "POST":
            return response(request, {"message": "Locked"}, 422)
        return gh_handler(request)

    adapter = github(refused)
    with pytest.raises(FactoryError) as error:
        await adapter.add_comment(ticket(number="4"), "Plan")
    assert error.value.code == "comment_error"
    await adapter.close()
