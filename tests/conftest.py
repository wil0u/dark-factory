import json

import pytest

from dark_factory.config import Workflow


@pytest.fixture
def workflow_path(tmp_path):
    path = tmp_path / "WORKFLOW.md"
    path.write_text(
        "---\ntracker:\n  kind: demo\n  active_states: [Ready]\n"
        "  terminal_states: [Done]\n---\n{{ issue.title }} {{ attempt }}\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def workflow(workflow_path):
    return Workflow(workflow_path)


def response(request, payload, status=200, headers=None):
    import httpx

    return httpx.Response(status, json=payload, headers=headers, request=request)


class TestSecrets:
    def resolve(self, reference):
        return "test-token-not-for-production"


def json_body(request):
    return json.loads(request.content)
