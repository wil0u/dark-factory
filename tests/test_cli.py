import json
import logging
import sys
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from dark_factory import cli


@pytest.mark.parametrize("demo", [False, True])
def test_desktop_starts_with_no_standard_streams(tmp_path, monkeypatch, demo):
    """Match PyInstaller --windowed rather than testing only a console process."""
    observed = {}
    loggers = [logging.getLogger(name) for name in ("dark_factory", "uvicorn", "uvicorn.error")]
    original = [(logger, list(logger.handlers), logger.level, logger.propagate) for logger in loggers]

    def create_window(title, url, **kwargs):
        observed["url"] = url
        return SimpleNamespace()

    def start(**kwargs):
        location = urlsplit(observed["url"])
        token = parse_qs(location.fragment)["token"][0]
        with httpx.Client(
            base_url=f"{location.scheme}://{location.netloc}", headers={"Authorization": f"Bearer {token}"}
        ) as client:
            response = client.get("/api/v1/state")
            assert response.status_code == 200
            observed["state"] = response.json()
        logging.getLogger("uvicorn.error").warning("Windowed backend test warning")

    try:
        with monkeypatch.context() as patch:
            patch.setitem(sys.modules, "webview", SimpleNamespace(create_window=create_window, start=start))
            patch.setattr(sys, "stdout", None)
            patch.setattr(sys, "stderr", None)
            cli.main(["desktop", "--data-dir", str(tmp_path), *(["--demo"] if demo else [])])
        assert observed["state"]["demo"] is demo
        messages = [
            json.loads(line)["message"] for line in (tmp_path / "factory.log").read_text().splitlines()
        ]
        assert "Windowed backend test warning" in messages
    finally:
        new_handlers = set()
        for logger, handlers, level, propagate in original:
            new_handlers.update(handler for handler in logger.handlers if handler not in handlers)
            logger.handlers = handlers
            logger.setLevel(level)
            logger.propagate = propagate
        for handler in new_handlers:
            handler.close()


def test_smoke_test_reports_rendered_window_and_closes_it(tmp_path, monkeypatch):
    closed = []
    output = tmp_path / "ready.json"
    window = SimpleNamespace(evaluate_js=lambda _: True, destroy=lambda: closed.append(True))
    if sys.platform == "linux":
        window.run_js = window.evaluate_js
        window.native = SimpleNamespace(destroy=window.destroy)
        glib = SimpleNamespace(idle_add=lambda callback: callback())
        monkeypatch.setitem(sys.modules, "gi.repository", SimpleNamespace(GLib=glib))
    cli._desktop_smoke_test(window, output)
    assert json.loads(output.read_text()) == {"ready": True, "desktop_rendered": True}
    assert closed == [True]


def test_positional_workflow_saves_auto_approve_labels_and_rejects_wildcards(
    tmp_path, monkeypatch, workflow_path
):
    from dark_factory.store import Store

    repo = tmp_path / "repo"
    repo.mkdir()
    data = tmp_path / "data"

    monkeypatch.setattr(cli.uvicorn.Server, "run", lambda self, sockets=None: None)
    cli.main(
        [
            "serve",
            str(workflow_path),
            "--repository",
            str(repo),
            "--data-dir",
            str(data),
            "--auto-approve-label",
            "Agent-Ready",
            "--auto-approve-label",
            "quick-fix",
        ]
    )
    store = Store(data)
    try:
        assert store.settings().sources[0].auto_approve_labels == ["agent-ready", "quick-fix"]
    finally:
        store.close()

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "serve",
                str(workflow_path),
                "--repository",
                str(repo),
                "--data-dir",
                str(data),
                "--auto-approve-label",
                "agent-*",
            ]
        )
    assert exc.value.code == 2
