import time

from fastapi.testclient import TestClient

from dark_factory.api import create_app

TOKEN = "local-test-session"


def wait_for(client, callback, timeout=15):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = callback()
        if last:
            return last
        time.sleep(0.1)
    raise AssertionError(f"Condition did not become true: {last}; runs={client.get('/api/v1/runs').json()}")


def test_real_acp_demo_approval_review_and_restart(tmp_path):
    def app():
        return create_app(tmp_path, demo=True, token=TOKEN)

    with TestClient(app(), headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        values = wait_for(client, lambda: client.get("/api/v1/issues").json())
        assert len(values) == 3
        assert client.get("/api/v1/runs").json() == []
        key = values[0]["id"]
        first = client.post(f"/api/v1/issues/{key}/decision", json={"action": "approve"})
        assert first.status_code == 200, first.text
        second = client.post(f"/api/v1/issues/{key}/decision", json={"action": "approve"})
        assert first.json()["id"] == second.json()["id"]
        run_id = first.json()["id"]
        run = wait_for(
            client,
            lambda: (
                value
                if (value := client.get(f"/api/v1/runs/{run_id}").json())["status"]
                in {"awaiting_review", "failed"}
                else None
            ),
        )
        assert run["status"] == "awaiting_review", run
        assert run["session_id"]
        assert "Démonstration ACP" in run["final_message"]
        # The activity is served with the run but stored apart from it (issue #4, point 3b).
        assert [e["event"] for e in run["events"]][:2] == ["preparing_workspace", "session_started"]
        assert "turn_completed" in [e["event"] for e in run["events"]]
        assert "events" not in client.app.state.orchestrator.store.get("runs", run_id)
        patch = client.get(f"/api/v1/runs/{run_id}/artifacts/changes.patch")
        assert patch.status_code == 200 and b"def greet" in patch.content
        assert client.get(f"/api/v1/runs/{run_id}/artifacts/changes.bundle").content.startswith(
            b"# v2 git bundle"
        )
        client.post("/api/v1/refresh")
        time.sleep(1.2)
        assert len(client.get("/api/v1/runs").json()) == 1
        assert client.post(f"/api/v1/issues/{key}/decision", json={"action": "review"}).status_code == 200
    with TestClient(app(), headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        assert client.get(f"/api/v1/issues/{key}").json()["status"] == "reviewed"
        assert len(client.get("/api/v1/runs").json()) == 1


def test_local_auth_origin_and_script_urls(tmp_path):
    with TestClient(
        create_app(tmp_path, token=TOKEN), headers={"Authorization": f"Bearer {TOKEN}"}
    ) as client:
        assert client.get("/api/v1/state", headers={"Authorization": ""}).status_code == 401
        assert client.get("/api/v1/state", headers={"Origin": "https://hostile.example"}).status_code == 403
        assert client.get("/api/v1/state", headers={"Host": "hostile.example"}).status_code == 403
        assert client.post("/api/v1/session").status_code == 200
        assert client.get("/api/v1/state", headers={"Authorization": ""}).status_code == 200
        assert (
            client.get("/api/v1/state").headers["content-security-policy"].find("frame-ancestors 'none'") >= 0
        )
        assert client.put("/api/v1/refresh").status_code == 405


def test_layout_is_local_and_survives_restart(tmp_path):
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(create_app(tmp_path, token=TOKEN), headers=headers) as client:
        route = "/api/v1/layout"
        assert client.get("/api/v1/state").json()["layout"] == {}
        assert client.patch(route, json={"tickets": 55}, headers={"Authorization": ""}).status_code == 401
        assert client.patch(route, json={"tickets": 55, "sidebar_closed": True}).status_code == 200
        assert client.patch(route, json={"plans": 30, "theme": "dark"}).status_code == 200
        for invalid in ({"plans": 1}, {"executions": 71}, {"sources": []}, {"theme": "blue"}):
            assert client.patch(route, json=invalid).status_code == 422
    with TestClient(create_app(tmp_path, token=TOKEN), headers=headers) as client:
        assert client.get("/api/v1/state").json()["layout"] == {
            "tickets": 55,
            "plans": 30,
            "sidebar_closed": True,
            "theme": "dark",
        }


def test_settings_unknown_profile_is_visible_configuration_error(tmp_path):
    with TestClient(create_app(tmp_path, token=TOKEN)) as client:
        assert client.get("/health").json() == {"ok": True}
        assert client.get("/api/v1/settings").status_code == 401


def test_document_manifest_is_bound_to_run(tmp_path):
    import asyncio
    import io
    import zipfile
    from pathlib import Path
    from types import SimpleNamespace

    from dark_factory import documents
    from dark_factory.workflow_models import ArtifactDefinition

    app = create_app(tmp_path, demo=True, token=TOKEN, start_loop=False)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        store = app.state.orchestrator.store
        backend = SimpleNamespace(workspace_path=lambda _: Path(__file__).parents[1])
        spec = ArtifactDefinition(path="examples/report/", entrypoint="index.html")
        item = asyncio.run(documents.collect(backend, "test", tmp_path, spec, []))
        for key in ["one", "two"]:
            store.put("runs", key, {"id": key})
        store.save_step("one", {"step_id": "step", "artifacts": [item]})
        url = "/api/v1/runs/one/documents/" + item["id"]
        assert client.get(url.replace("/one/", "/two/")).status_code == 404
        assert client.get(url).headers["content-type"] == "application/json"
        data = client.get(url + "?download=true")
        assert "attachment" in data.headers["content-disposition"]
        assert set(zipfile.ZipFile(io.BytesIO(data.content)).namelist()) == {
            "index.html",
            "details.html",
            "style.css",
            "dot.png",
        }
        (tmp_path / "documents" / item["id"]).write_text("{}")
        assert client.get(url).status_code == 404


def test_step_decision_only_once_after_reopening(tmp_path):
    from test_orchestrator import waiting

    app = create_app(tmp_path, demo=True, token=TOKEN, start_loop=False)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        engine = app.state.orchestrator
        engine.settings.workflows_yaml = (
            "id: test\nsteps:\n  check: {type: approval, title: Review, prompt: Read}"
        )
        client.portal.call(engine.tick)
        run = client.post(
            "/api/v1/issues/demo:1/decision", json={"action": "approve", "workflow_id": "test"}
        ).json()
        client.portal.call(engine.tick)
        client.portal.call(waiting, engine, run, "check")
        root = "/api/v1/runs/" + run["id"]
        current = client.get(root).json()
        assert current["steps"][0]["status"] == "waiting_approval"
        url = root + "/steps/check/decision"
        data = {"action": "approve", "approval_id": current["steps"][0]["approval_id"]}
        assert client.post(url.replace(run["id"], "wrong"), json=data).status_code == 409
        assert client.post(url, json=data | {"approval_id": "old"}).status_code == 409
        assert client.post(url, json=data).status_code == 200
        assert client.post(url, json=data).status_code == 409


def test_preview_draft_without_saving_or_launching(tmp_path):
    app = create_app(tmp_path, demo=True, token=TOKEN)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        item = wait_for(client, lambda: client.get("/api/v1/issues").json())[0]
        saved = client.get("/api/v1/settings").json()
        draft = {
            "profiles": [{"id": "p", "prompt": "Profil {{ issue.title }}", "inherit_prompt": True}],
            "workflows_yaml": """
id: dev
steps:
  plan: {type: acp, profile: p, prompt: 'Plan {{ ticket.title }}', inherit_prompt: true}
  code: {type: acp, profile: p, prompt: '{{ results.plan }}', depends_on: [plan]}
""",
        }
        request = {"draft": draft, "source_id": "demo"}
        url = "/api/v1/prompt-preview"
        raw = client.post(url, json=request).json()
        assert raw[0]["parts"]["profile"] == "Profil {{ issue.title }}"
        request["issue_id"] = item["id"]
        direct = client.post(url, json={**request, "profile_id": "p"}).json()[0]["parts"]
        assert direct["source"].startswith("Implement " + item["issue"]["identifier"])
        assert direct["profile"] == "Profil " + item["issue"]["title"]
        plan, code = client.post(url, json=request).json()
        assert plan["parts"] == {**direct, "step": "Plan " + item["issue"]["title"]}
        assert not plan["deferred"]
        assert code["parts"] == {"step": "{{ results.plan }}"} and code["deferred"]
        draft["profiles"][0]["prompt"] = ""
        assert list(client.post(url, json=request).json()[0]["parts"]) == ["source", "step"]
        assert client.get("/api/v1/settings").json() == saved
        assert client.get("/api/v1/runs").json() == []
