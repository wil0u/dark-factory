from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn
from platformdirs import user_data_path

from .api import create_app
from .execution import build_backend


class StructuredFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps(
            {
                "at": self.formatTime(record),
                "level": record.levelname,
                "message": record.getMessage(),
                "context": getattr(record, "context", None),
                "exception": self.formatException(record.exc_info) if record.exc_info else None,
            },
            ensure_ascii=False,
        )


def configure_logging(directory):
    directory.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        directory / "factory.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(StructuredFormatter())
    handler.set_name("dark_factory_file")
    for name in ("dark_factory", "uvicorn"):
        logger = logging.getLogger(name)
        for previous in list(logger.handlers):
            if previous.get_name() == "dark_factory_file":
                logger.removeHandler(previous)
                previous.close()
        logger.setLevel(logging.INFO if name == "dark_factory" else logging.WARNING)
        logger.addHandler(handler)
        logger.propagate = False


def _desktop_smoke_test(window, output: Path):
    """Exercise the actual windowed executable without exposing the local session credential."""
    result = {"ready": False}
    try:
        deadline = time.monotonic() + 30
        evaluate = window.run_js if sys.platform == "linux" else window.evaluate_js
        while time.monotonic() < deadline:
            if evaluate("document.querySelector('.app-shell') !== null") is True:
                result = {"ready": True, "desktop_rendered": True}
                break
            time.sleep(0.1)
        if not result["ready"]:
            result["error"] = "Desktop did not render the application"
    except Exception as exc:
        result["error"] = type(exc).__name__
    finally:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result), encoding="utf-8")
        if sys.platform == "linux":
            # A hidden GTK window never signals "shown", which pywebview.destroy waits for.
            from gi.repository import GLib

            GLib.idle_add(window.native.destroy)
        else:
            window.destroy()


async def doctor(settings, directory):
    """Runtime checks, then whether each source's token can create tickets (never blocking)."""
    from .agent_auth import authentication_checks
    from .config import Workflow
    from .secrets import Secrets
    from .trackers import build_tracker, write_checks

    result = await build_backend(settings, directory).doctor()
    result = await authentication_checks(result, settings)
    adapters, failed = {}, []
    for source in settings.sources:
        try:
            adapters[source.id] = build_tracker(
                Workflow(Path(source.source_config)).config.tracker, Secrets()
            )
        except Exception:
            failed.append(
                {
                    "name": f"{source.id} · ticket creation",
                    "optional": True,
                    "ready": False,
                    "message": "Tracker configuration could not be loaded",
                }
            )
    try:
        checks = await write_checks(adapters)
    finally:
        for adapter in adapters.values():
            await adapter.close()
    if isinstance(result.get("checks"), list):
        result["checks"] = [*result["checks"], *checks, *failed]
    return result


async def microsoft_login(tenant, client_id, secret_name):
    """Signs a Microsoft 365 source in with the user's account, then saves its refresh token."""
    from .microsoft import poll_device_login, start_device_login
    from .secrets import Secrets

    login = await start_device_login(tenant, client_id)
    print(f"Ouvrez {login['verification_uri']} et saisissez le code {login['user_code']}", flush=True)
    deadline, interval = time.monotonic() + login["expires_in"], login["interval"]
    while time.monotonic() < deadline:
        await asyncio.sleep(interval)
        result = await poll_device_login(tenant, client_id, login["device_code"])
        if result["status"] == "done":
            Secrets().save(secret_name, result["refresh_token"])
            print(f"Connecté : jeton enregistré dans le coffre sous keyring:{secret_name}")
            return
        if result["status"] == "slow_down":
            interval += 5
        elif result["status"] in {"expired", "denied"}:
            break
    raise SystemExit("Connexion Microsoft 365 abandonnée ou expirée")


def main(argv=None):
    # Frozen demo subprocess reuses the GUI executable without opening a window.
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "--local-process":
        from .runtime.local_process import main as process_main

        raise SystemExit(process_main(arguments[1]))
    if arguments and arguments[0] == "--demo-agent":
        from .demo_agent import main as agent_main

        agent_main(arguments[1])
        return
    parser = argparse.ArgumentParser(description="Dark Factory — approved coding work over ACP")
    parser.add_argument(
        "command",
        choices=["serve", "desktop", "doctor", "mcp", "m365-login"],
        nargs="?",
        default="desktop",
    )
    parser.add_argument(
        "workflow",
        nargs="?",
        metavar="source_config",
        help="Optional Markdown configuration for a single source",
    )
    parser.add_argument("--repository", help="Local Git repository for a positional source configuration")
    parser.add_argument("--base-ref", default="HEAD")
    parser.add_argument(
        "--auto-approve-label",
        action="append",
        default=[],
        help="Tag that auto-starts eligible tickets for a positional source configuration (repeatable)",
    )
    parser.add_argument("--data-dir", type=Path)
    from .mcp_server import TICKET_TOOLS

    parser.add_argument("--ticket-action", choices=list(TICKET_TOOLS), action="append", default=[])
    parser.add_argument("--run-id", help="Current Dark Factory run for --ticket-action")
    parser.add_argument(
        "--demo", action="store_true", help="Use generated tickets and a deterministic ACP agent"
    )
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--open", action="store_true", help="Open the browser when serving")
    parser.add_argument(
        "--allow-write",
        action="store_true",
        help="mcp: also offer create_ticket, which opens tickets on the sources' trackers",
    )
    parser.add_argument("--tenant", default="organizations", help="m365-login: tenant ID or domain")
    parser.add_argument("--client-id", help="m365-login: application (client) ID registered in Entra ID")
    parser.add_argument("--secret", help="m365-login: vault name of the source's secret")
    parser.add_argument("--smoke-test-output", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(arguments)
    directory = (
        args.data_dir or user_data_path("DarkFactory-Demo" if args.demo else "DarkFactory", appauthor=False)
    ).resolve()
    if args.command == "mcp":
        # stdout carries the protocol: nothing else may print, and the app's log file stays its own.
        from .mcp_server import main as mcp_main

        if args.ticket_action and (args.allow_write or args.demo or not args.run_id):
            parser.error("--ticket-action requires --run-id and local mode")
        raise SystemExit(
            mcp_main(directory, allow_write=args.allow_write, actions=args.ticket_action, run_id=args.run_id)
        )
    if args.command == "m365-login":
        if not args.client_id or not args.secret:
            parser.error("m365-login needs --client-id and --secret")
        from .domain import FactoryError

        try:
            asyncio.run(microsoft_login(args.tenant, args.client_id, args.secret))
        except FactoryError as exc:
            raise SystemExit(exc.message) from exc
        return
    directory.mkdir(parents=True, exist_ok=True)
    configure_logging(directory)
    if args.command == "doctor":
        from .store import Store

        store = Store(directory)
        try:
            result = asyncio.run(doctor(store.settings(), directory))
            print(json.dumps(result, indent=2))
            if not result["ready"]:
                raise SystemExit(1)
        except Exception as exc:
            print(json.dumps({"ready": False, "error": str(exc)}))
            raise SystemExit(1) from exc
        finally:
            store.close()
        return
    if args.workflow:
        from pydantic import ValidationError

        from .config import Workflow
        from .domain import Settings, Source
        from .store import Store

        workflow = Path(args.workflow).resolve()
        Workflow(workflow)  # Fail explicitly before starting any listeners.
        if not args.repository:
            parser.error("--repository is required with a source configuration path")
        try:
            source = Source(
                id="default",
                source_config=str(workflow),
                repository=str(Path(args.repository).resolve()),
                base_ref=args.base_ref,
                auto_approve_labels=args.auto_approve_label,
            )
        except ValidationError as exc:
            parser.error(str(exc))
        store = Store(directory)
        store.save_settings(Settings(sources=[source]))
        store.close()
    token = secrets.token_urlsafe(32)
    app = create_app(directory, demo=args.demo, token=token)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", args.port))
    port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}/#token={token}"
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            # PyInstaller's windowed bootloader sets sys.stdout/sys.stderr to None.
            # Keep our file logger; Uvicorn's default formatter probes stdout.isatty().
            log_config=None,
            use_colors=False,
            access_log=False,
            loop="asyncio",
            timeout_graceful_shutdown=30,
        )
    )
    if args.command == "serve":
        print("Dark Factory" + (" — DEMONSTRATION" if args.demo else ""), flush=True)
        print(url, flush=True)
        if args.open:
            threading.Timer(1, lambda: webbrowser.open(url)).start()
        server.run(sockets=[listener])
        return
    try:
        import webview
    except ImportError:
        parser.error("Install the desktop extra: uv sync --extra desktop")
    worker = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    worker.start()
    for _ in range(300):
        if server.started:
            break
        if not worker.is_alive():
            raise SystemExit("Backend failed to start. Inspect the application log.")
        time.sleep(0.05)
    else:
        server.should_exit = True
        raise SystemExit("Backend startup timed out")
    window = webview.create_window(
        "Dark Factory" + (" · Démonstration" if args.demo else ""),
        url,
        width=1280,
        height=860,
        min_size=(820, 600),
        text_select=True,
        hidden=args.smoke_test_output is not None,
    )
    try:
        webview.start(
            func=_desktop_smoke_test if args.smoke_test_output else None,
            args=(window, args.smoke_test_output) if args.smoke_test_output else None,
            gui="edgechromium" if os.name == "nt" else None,
            storage_path=str(directory / "webview"),
            private_mode=True,
        )
    finally:
        app.state.closing = True
        server.should_exit = True
        worker.join(timeout=40)


if __name__ == "__main__":
    main()
