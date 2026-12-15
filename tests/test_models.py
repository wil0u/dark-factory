"""Choice of the model an agent works with (roadmap, lot 1)."""

import pytest
from acp.schema import SessionConfigOptionSelect, SessionConfigSelectGroup, SessionConfigSelectOption
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_demo_api import TOKEN, wait_for
from test_orchestrator import setup

from dark_factory.agents import ACPSession, model_option
from dark_factory.api import create_app
from dark_factory.config import AgentConfig
from dark_factory.domain import AgentProfile, FactoryError


def select(options, current="a", category="model", option_id="model"):
    return SessionConfigOptionSelect(
        id=option_id, name="Model", category=category, current_value=current, options=options
    )


def choice(value):
    return SessionConfigSelectOption(value=value, name=value.upper())


def test_model_argument_is_added_to_the_command_only_when_a_model_is_chosen():
    profile = AgentProfile(command=["dcode", "--acp"], model_arg=["--model", "{model}"])
    assert profile.with_model("anthropic:claude-sonnet-5").command == [
        "dcode",
        "--acp",
        "--model",
        "anthropic:claude-sonnet-5",
    ]
    assert profile.with_model(None).command == ["dcode", "--acp"]
    assert AgentProfile().with_model("x").command == ["dcode", "--acp"]


@pytest.mark.parametrize(
    "fields",
    [
        {"model_arg": ["--model"]},
        {"models": ["bad model"]},
        {"default_model": "--model=$(id)"},
    ],
)
def test_profile_rejects_unusable_model_settings(fields):
    with pytest.raises(ValidationError):
        AgentProfile(**fields)


def test_profile_deduplicates_models_and_clears_an_empty_default():
    profile = AgentProfile(models=["a", " a ", "", "b"], default_model=" ")
    assert profile.models == ["a", "b"] and profile.default_model is None


def test_model_option_reads_flat_and_grouped_values():
    assert model_option([select([choice("a"), choice("b")])]) == (
        "model",
        [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
        "a",
    )
    grouped = select([SessionConfigSelectGroup(group="g", name="G", options=[choice("c")])], current="c")
    assert model_option([grouped])[1] == [{"id": "c", "name": "C"}]
    # Another category is not a model, even if its ID says so.
    assert model_option([select([choice("a")], category="mode")]) is None
    assert model_option(None) is None


class OptionConnection:
    def __init__(self):
        self.calls = []

    async def set_config_option(self, **kwargs):
        self.calls.append(kwargs)


def session_for(model, announced, profile=None):
    events = []

    async def emit(event):
        events.append(event)

    session = ACPSession(None, "df-test", profile or AgentProfile(), AgentConfig(), emit, model=model)
    session.conn, session.session_id, session.announced = OptionConnection(), "s", announced
    return session, events


async def test_session_selects_the_model_over_acp():
    session, events = session_for("b", ("model", [{"id": "a"}, {"id": "b"}], "a"))
    await session.select_model()
    assert session.conn.calls == [{"config_id": "model", "session_id": "s", "value": "b"}]
    assert events[-1] == {"event": "model_selected", "session_id": "s", "model": "b"}


async def test_session_does_not_reselect_the_current_model():
    session, _ = session_for("a", ("model", [{"id": "a"}], "a"))
    await session.select_model()
    assert session.conn.calls == []


@pytest.mark.parametrize("announced", [None, ("model", [{"id": "a"}], "a")])
async def test_session_refuses_a_model_the_agent_cannot_take(announced):
    session, _ = session_for("z", announced)
    with pytest.raises(FactoryError) as error:
        await session.select_model()
    assert error.value.code == "model_unsupported" and not error.value.retryable


def test_model_passed_as_argument_skips_acp():
    profile = AgentProfile(model_arg=["--model", "{model}"])
    session, _ = session_for("z", None, profile)
    assert session.model is None and session.profile.command[-2:] == ["--model", "z"]


async def test_discovery_reads_and_caches_the_demo_agent_models(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        view = await engine.discover("dcode")
        assert view["selection"] == "acp"
        assert [m["id"] for m in view["models"]] == ["demo-standard", "demo-rapide"]
        assert view["agent_default"] == "demo-standard" and view["error"] is None
        assert store.agent_models("dcode")["acp"] is True
        with pytest.raises(FactoryError) as error:
            await engine.discover("missing")
        assert error.value.code == "profile_not_found"
    finally:
        await engine.close()
        store.close()


async def test_declared_models_come_first_and_a_changed_command_forgets_the_cache(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        await engine.discover("dcode")
        profile = engine.settings.profiles[0]
        profile.models = ["mine", "demo-rapide"]
        view = engine.models_view(profile, engine.announced_models(profile))
        assert [(m["id"], m["declared"], m["announced"]) for m in view["models"]] == [
            ("mine", True, False),
            ("demo-rapide", True, True),
            ("demo-standard", False, True),
        ]
        profile.command = ["other-agent"]
        assert engine.announced_models(profile) is None
    finally:
        await engine.close()
        store.close()


async def test_launch_refuses_a_model_before_starting(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        with pytest.raises(FactoryError) as error:
            await engine.decide("demo:1", "approve", model="bad model")
        assert error.value.code == "invalid_model"
        await engine.discover("dcode")
        with pytest.raises(FactoryError) as error:
            await engine.decide("demo:1", "approve", model="unknown")
        assert error.value.code == "model_unsupported"
        profile = engine.settings.profiles[0]
        engine.remember_models(profile, None)
        with pytest.raises(FactoryError) as error:
            await engine.decide("demo:1", "approve", model="demo-rapide")
        assert error.value.code == "model_unsupported" and "model_arg" in error.value.message
        # With a model argument, any well-formed model can be launched.
        profile.model_arg = ["--model", "{model}"]
        run = await engine.decide("demo:1", "approve", model="unknown")
        assert run["model"] == "unknown"
        assert not engine.running and store.get("runs", run["id"])["status"] == "queued"
    finally:
        await engine.close()
        store.close()


async def test_default_model_applies_and_a_correction_keeps_the_previous_model(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        engine.settings.profiles[0].default_model = "demo-standard"
        run = await engine.decide("demo:1", "approve")
        assert run["model"] == "demo-standard"
        run["status"] = "awaiting_review"
        store.put("runs", run["id"], run)
        item = store.get("issues", "demo:1")
        item["status"] = "awaiting_review"
        store.put("issues", "demo:1", item)
        engine.settings.profiles[0].default_model = None
        assert (await engine.decide("demo:1", "correct", "Fix it"))["model"] == "demo-standard"
    finally:
        await engine.close()
        store.close()


def test_demo_run_uses_the_chosen_model_over_acp(tmp_path):
    with TestClient(
        create_app(tmp_path, demo=True, token=TOKEN), headers={"Authorization": f"Bearer {TOKEN}"}
    ) as client:
        values = wait_for(client, lambda: client.get("/api/v1/issues").json())
        models = client.get("/api/v1/profiles/dcode/models").json()
        assert {m["id"] for m in models["models"]} == {"demo-standard", "demo-rapide"}
        launched = client.post(
            f"/api/v1/issues/{values[0]['id']}/decision", json={"action": "approve", "model": "demo-rapide"}
        )
        assert launched.status_code == 200, launched.text
        run_id = launched.json()["id"]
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
        assert run["model"] == "demo-rapide"
        selected = [e for e in run["events"] if e["event"] == "model_selected"]
        assert selected and selected[0]["model"] == "demo-rapide"
        refused = client.post(
            f"/api/v1/issues/{values[1]['id']}/decision", json={"action": "approve", "model": "gpt-x"}
        )
        assert refused.status_code == 400 and refused.json()["error"]["code"] == "model_unsupported"
        assert client.get("/api/v1/profiles/nope/models").status_code == 404
        assert client.get("/api/v1/sources/demo/models").json()["profile_id"] == "dcode"
        assert client.get("/api/v1/sources/nope/models").status_code == 404


async def test_launch_discovers_the_agent_first_to_refuse_before_starting(tmp_path):
    store, engine = await setup(tmp_path)
    try:
        assert store.agent_models("dcode") is None
        with pytest.raises(FactoryError) as error:
            await engine.decide("demo:1", "approve", model="gpt-x")
        assert error.value.code == "model_unsupported"
        assert store.agent_models("dcode")["acp"] is True
        assert store.find("runs", "issue_id", ["demo:1"]) == []
    finally:
        await engine.close()
        store.close()


async def test_model_is_part_of_the_approval(tmp_path):
    from dark_factory.domain import digest
    from dark_factory.orchestrator import approval_profile_hash

    store, engine = await setup(tmp_path)
    try:
        profile = engine.settings.profiles[0]
        assert approval_profile_hash(profile, None) == digest(profile.model_dump())
        assert approval_profile_hash(profile, "a") != approval_profile_hash(profile, "b")
        run = await engine.decide("demo:1", "approve", model="demo-rapide")
        issue = engine.sources["demo"]["adapter"].issues[0]
        assert engine.approval_matches(run, issue)
        assert not engine.approval_matches({**run, "model": "demo-standard"}, issue)
    finally:
        await engine.close()
        store.close()
