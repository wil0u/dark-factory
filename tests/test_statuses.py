"""Guard against misspelled run/issue statuses in the orchestrator.

Runs and tracked issues are stored as plain dicts, so a typo such as
"awaiting_reveiw" raises nothing: the run just sits in a state nothing handles.
These tests read orchestrator.py and check every status literal it writes or
compares against the allowed set declared in domain.py.
"""

import ast
from pathlib import Path

from dark_factory import orchestrator
from dark_factory.domain import ISSUE_STATUSES, RUN_STATUSES

SOURCE = Path(orchestrator.__file__).read_text(encoding="utf-8")


def strings(node):
    """String constants a status expression can evaluate to."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.IfExp):
        yield from strings(node.body)
        yield from strings(node.orelse)
    elif isinstance(node, (ast.Set, ast.Tuple, ast.List)):
        for element in node.elts:
            yield from strings(element)


def is_status(node):
    """`x["status"]` or the local `outcome` that ends up in run["status"]."""
    if isinstance(node, ast.Subscript):
        key = node.slice
        return isinstance(key, ast.Constant) and key.value == "status"
    return isinstance(node, ast.Name) and node.id == "outcome"


def status_literals(source):
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "status":
                    found += [(node.lineno, s) for s in strings(value)]
        elif (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "update"
        ):
            for keyword in node.keywords:
                if keyword.arg == "status":
                    found += [(node.lineno, s) for s in strings(keyword.value)]
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                    pairs = zip(target.elts, node.value.elts, strict=False)
                else:
                    pairs = [(target, node.value)]
                for left, right in pairs:
                    if is_status(left):
                        found += [(node.lineno, s) for s in strings(right)]
        elif isinstance(node, ast.Compare) and is_status(node.left):
            for comparator in node.comparators:
                found += [(node.lineno, s) for s in strings(comparator)]
    return found


def test_issue_statuses_extend_run_statuses():
    assert RUN_STATUSES < ISSUE_STATUSES


def test_orchestrator_only_uses_declared_statuses():
    found = status_literals(SOURCE)
    # The scan must keep seeing the orchestrator's statuses, or this test proves nothing.
    assert len(found) > 30
    assert {s for _, s in found} >= RUN_STATUSES
    unknown = [(line, s) for line, s in found if s not in ISSUE_STATUSES]
    assert not unknown, f"Undeclared statuses in orchestrator.py (line, value): {unknown}"


def test_scan_detects_a_misspelled_status():
    for snippet in (
        'run["status"] = "awaiting_reveiw"',
        'run.update(status="faild")',
        'if item["status"] in {"queued", "retryng"}: pass',
        'outcome, error = "complete", None',
        'value = {"status": "queud"}',
    ):
        assert [s for _, s in status_literals(snippet) if s not in ISSUE_STATUSES], snippet
