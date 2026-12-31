import pytest
from pydantic import ValidationError

from dark_factory.config import Workflow, expand_path
from dark_factory.domain import FactoryError, Issue, Source, workspace_key


def issue(**kwargs):
    return Issue(id="1", identifier="TEST-1", title="A task", state="Ready", dispatchable=True, **kwargs)


def test_strict_templates(workflow, workflow_path):
    assert workflow.render(issue(), None).startswith("A task")
    workflow_path.write_text(workflow_path.read_text() + "{{ unknown.variable }}")
    workflow.reload()
    with pytest.raises(FactoryError, match="unknown"):
        workflow.render(issue(), 1)


def test_strict_filters(workflow, workflow_path):
    workflow_path.write_text(workflow_path.read_text() + "{{ issue.title | imaginary_filter }}")
    workflow.reload()
    with pytest.raises(FactoryError):
        workflow.render(issue(), None)


def test_reload_keeps_good_configuration_but_blocks_dispatch(workflow, workflow_path):
    old_hash = workflow.hash
    workflow_path.write_text("---\ntracker: [\n---\nbroken")
    assert workflow.reload() is False
    assert workflow.hash == old_hash
    assert workflow.error["code"] == "workflow_parse_error"
    assert workflow.config.tracker.kind == "demo"


@pytest.mark.parametrize(
    "text,code",
    [
        ("---\n[]\n---\nbody", "workflow_front_matter_not_a_map"),
        ("---\ntracker: {}", "workflow_parse_error"),
        ("---\ncodex: {}\n---\nbody", "obsolete_codex_config"),
    ],
)
def test_invalid_workflow(tmp_path, text, code):
    path = tmp_path / "WORKFLOW.md"
    path.write_text(text)
    with pytest.raises(FactoryError) as error:
        Workflow(path)
    assert error.value.code == code


def test_normalization_and_blank_required_label(workflow):
    value = issue(labels=[" Ready ", "ready", ""])
    assert value.labels == ["ready"]
    workflow.config.tracker.required_labels = [" READY "]
    assert workflow.eligible(value)
    workflow.config.tracker.required_labels = [""]
    assert not workflow.eligible(value)


def test_fingerprint_ignores_cosmetic_provider_timestamps():
    first = issue()
    second = first.model_copy(update={"native_ref": {"revision": 9}})
    assert first.fingerprint() == second.fingerprint()
    assert first.fingerprint() != first.model_copy(update={"title": "Different task"}).fingerprint()


def test_keys_are_contained_and_collision_resistant(tmp_path):
    keys = [workspace_key(x) for x in ["A/B", "A?B", "..", ".", "C:\\Windows", "a" * 500, "ABC-1"]]
    assert len(set(keys)) == len(keys)
    assert keys[-1] == "ABC-1"
    assert all((tmp_path / key).resolve().is_relative_to(tmp_path.resolve()) for key in keys)
    assert all(len(key) <= 140 for key in keys)


def test_path_resolution(tmp_path, monkeypatch):
    monkeypatch.setenv("DF_TEST_ROOT", "work")
    assert expand_path("$DF_TEST_ROOT", tmp_path) == tmp_path / "work"


def test_source_auto_approve_labels_validation_and_matching():
    source = Source(
        id="app",
        workflow="/tmp/WORKFLOW.md",
        repository="/tmp/repo",
        auto_approve_labels=["  Agent-Ready ", "agent-ready", "", "   ", "Auto-Fix"],
    )
    assert source.auto_approve_labels == ["agent-ready", "auto-fix"]
    assert source.matching_auto_approve_label(["Agent-Ready"]) == "agent-ready"
    assert source.matching_auto_approve_label(["auto-fix", "agent-ready"]) == "agent-ready"
    assert source.matching_auto_approve_label(["AUTO-FIX"]) == "auto-fix"
    assert source.matching_auto_approve_label(["not-agent-ready", "agent-ready-draft"]) is None
    assert source.matching_auto_approve_label([]) is None

    manual = Source(id="manual", workflow="/tmp/WORKFLOW.md", repository="/tmp/repo")
    assert manual.auto_approve_labels == []
    assert manual.matching_auto_approve_label(["agent-ready"]) is None

    for invalid in [["*"], ["agent-*"], ["a,b"], ["x" * 101], [f"tag-{i}" for i in range(21)]]:
        with pytest.raises(ValidationError):
            Source(
                id="bad",
                workflow="/tmp/WORKFLOW.md",
                repository="/tmp/repo",
                auto_approve_labels=invalid,
            )


def test_profile_inheritance_and_blank_fallback(workflow):
    from dark_factory.domain import AgentProfile

    source = workflow.render(issue(), None)
    custom = "Review {{ issue.identifier }}."
    assert workflow.render(issue(), None, prompt=custom) == "Review TEST-1."
    for inherit in [False, True]:
        empty = AgentProfile(prompt="  ", inherit_prompt=inherit)
        assert workflow.render(issue(), None, prompt=empty.prompt, inherit_prompt=inherit) == source
    combined = workflow.render(issue(), None, prompt=custom, inherit_prompt=True)
    assert combined == source + "\n\nReview TEST-1."
