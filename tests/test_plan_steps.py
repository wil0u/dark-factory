"""Lot 3, end: a model per step (planning, implementation) and the plan published on its ticket."""

import asyncio

import pytest
from conftest import json_body, response
from fastapi.testclient import TestClient
from test_create_issues import azure, azure_handler
from test_plans import PLAN, TOKEN, RecordingSession, generated, wait_for
from test_trackers import gh_handler, github, gitlab, gl_handler

from dark_factory.api import create_app
from dark_factory.demo import configure_demo
from dark_factory.domain import AgentProfile, FactoryError, Issue, Settings
from dark_factory.orchestrator import Orchestrator
from dark_factory.store import Store
from dark_factory.trackers import DemoAdapter


class ModelSession(RecordingSession):
    models: list = []

    def __init__(self, backend, name, profile, config, emit, mcp_servers=(), *, read_only=False, model=None):
        super().__init__(backend, name, profile, config, emit, mcp_servers, read_only=read_only)
        type(self).models.append((read_only, model))


async def engine_with(tmp_path, **profile):
    ModelSession.models = []
    store = Store(tmp_path)
    backend = await configure_demo(store)
    settings = store.settings()
    store.save_settings(
        Settings.model_validate({**settings.model_dump(), "profiles": [AgentProfile(**profile).model_dump()]})
    )
    engine = Orchestrator(store, demo=True, backend=backend, session_factory=ModelSession)
    await engine.configure_sources()
    await engine.tick(force=True)
    return store, engine


async def test_planning_and_implementation_each_have_their_model(tmp_path):
    store, engine = await engine_with(
        tmp_path, models=["strong", "fast"], default_model="fast", model_arg=["--model", "{model}"]
    )
    try:
        plan = await generated(engine, await engine.planner.generate("demo:1", "strong"))
        assert plan["model"] == "strong" and plan["versions"][-1]["model"] == "strong"
        # A revision keeps the model that wrote the plan unless another one is chosen.
        plan = await generated(engine, await engine.planner.revise(plan["id"], "Plus court"))
        assert plan["versions"][-1]["model"] == "strong"
        plan = await generated(engine, await engine.planner.revise(plan["id"], "Encore", "fast"))
        assert plan["versions"][-1]["model"] == "fast"
        # A hand-written version has no model.
        plan = await engine.planner.edit(plan["id"], PLAN + "\n3. Fin.")
        assert plan["versions"][-1]["model"] is None
        await engine.planner.validate(plan["id"])

        # The implementation has its own model.
        run = await engine.decide("demo:1", "approve", model="strong", plan_id=plan["id"])
        assert run["model"] == "strong" and run["plan_id"] == plan["id"]
        await engine.tick()
        await asyncio.wait_for(asyncio.gather(*list(engine.running.values()), return_exceptions=True), 10)
        assert ModelSession.models == [(True, "strong"), (True, "strong"), (True, "fast"), (False, "strong")]

        # Without a choice, a new plan uses the profile's default model.
        other = await generated(engine, await engine.planner.generate("demo:2"))
        assert other["model"] == "fast"
        with pytest.raises(FactoryError) as error:
            await engine.planner.generate("demo:3", "bad model")
        assert error.value.code == "invalid_model"
        assert not store.find("plans", "issue_id", ["demo:3"])
    finally:
        await engine.close()
        store.close()


async def test_planning_refuses_a_model_the_agent_does_not_offer(tmp_path):
    store, engine = await engine_with(tmp_path)
    try:
        engine.remember_models(engine.settings.profiles[0], ("model", [{"id": "a", "name": "A"}], "a"))
        with pytest.raises(FactoryError) as error:
            await engine.planner.generate("demo:1", "z")
        assert error.value.code == "model_unsupported"
        assert not store.find("plans", "issue_id", ["demo:1"])
        plan = await generated(engine, await engine.planner.generate("demo:1", "a"))
        assert plan["model"] == "a" and ModelSession.models == [(True, "a")]
    finally:
        await engine.close()
        store.close()


async def test_plan_is_published_on_its_ticket(tmp_path, monkeypatch):
    store, engine = await engine_with(tmp_path)
    try:
        plan = await generated(engine, await engine.planner.generate("demo:1"))
        adapter = engine.sources[plan["source_id"]]["adapter"]
        plan = await engine.planner.publish(plan["id"])
        assert {k: plan["published"][k] for k in ("version", "validated", "url")} == {
            "version": 1,
            "validated": False,
            "url": "https://example.com/tickets/1",
        }
        [comment] = adapter.comments["demo:1"]
        assert comment.startswith("## Plan d'implémentation\n\n" + PLAN)
        assert "Version 1 (brouillon" in comment

        # Once validated, the validated version is published.
        await engine.planner.validate(plan["id"])
        plan = await engine.planner.publish(plan["id"])
        assert plan["published"]["validated"] is True
        assert "Version 1 (validée)" in adapter.comments["demo:1"][-1]

        monkeypatch.delattr(DemoAdapter, "add_comment")
        with pytest.raises(FactoryError) as error:
            await engine.planner.publish(plan["id"])
        assert error.value.code == "comment_unsupported"
    finally:
        await engine.close()
        store.close()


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


def test_plan_api_takes_a_model_and_publishes(tmp_path):
    with TestClient(
        create_app(tmp_path, demo=True, token=TOKEN), headers={"Authorization": f"Bearer {TOKEN}"}
    ) as client:
        key = wait_for(lambda: client.get("/api/v1/issues").json())[0]["id"]
        refused = client.post(f"/api/v1/issues/{key}/plans", json={"model": "bad model"})
        assert refused.status_code == 400 and refused.json()["error"]["code"] == "invalid_model"
        created = client.post(f"/api/v1/issues/{key}/plans")
        assert created.status_code == 201, created.text
        plan_id = created.json()["id"]
        wait_for(lambda: client.get(f"/api/v1/plans/{plan_id}").json()["status"] == "draft")
        published = client.post(f"/api/v1/plans/{plan_id}/publish")
        assert published.status_code == 200, published.text
        assert published.json()["published"]["version"] == 1


async def test_replace_description_on_gitlab_and_azure():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path, json_body(request)))
        return response(request, {}, 200)

    adapter = gitlab(handler)
    await adapter.update_description(ticket(project_id="7", iid="4"), "# Revised")
    await adapter.close()
    adapter = azure(handler)
    await adapter.update_description(ticket(work_item_id="51", revision=6), "<b>x</b>\ny")
    await adapter.close()
    assert calls == [
        ("PUT", "/api/v4/projects/7/issues/4", {"description": "# Revised"}),
        (
            "PATCH",
            "/org/Project/_apis/wit/workItems/51",
            [
                {"op": "test", "path": "/rev", "value": 6},
                {"op": "add", "path": "/fields/System.Description", "value": "&lt;b&gt;x&lt;/b&gt;<br>y"},
            ],
        ),
    ]
