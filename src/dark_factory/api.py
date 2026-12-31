from __future__ import annotations

import asyncio
import hmac
import json
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import documents, excel_setup, microsoft, sessions, worktrees
from .domain import FactoryError, Settings
from .instance import InstanceLock
from .orchestrator import Orchestrator
from .publish import publish_pull_request
from .sources import SourceDraft, SourceUpdate, check_source, create_source, source_profile, update_source
from .store import Store
from .workflow_engine import acp_parts

SECRET_NAME = re.compile(r"[A-Za-z0-9_.-]{1,100}")


class PromptPreview(BaseModel, extra="forbid"):
    source_id: str
    issue_id: str | None = None
    profile_id: str | None = None
    draft: Settings


class StepDecision(BaseModel, extra="forbid"):
    approval_id: str
    action: Literal["approve", "reject", "cancel"]
    comment: str = Field(default="", max_length=10000)


class OpenWorktree(BaseModel, extra="forbid"):
    target: Literal["folder", "vscode", "zed"]


class ResumeSession(BaseModel, extra="forbid"):
    step_id: str | None = None
    target: Literal["zed", "zed_terminal", "vscode", "claude_code", "acp_id"]


class Decision(BaseModel, extra="forbid"):
    workflow_id: str | None = None
    action: str
    message: str = Field(default="", max_length=20000)
    # Empty: the profile's default model, or the previous run's for a resume or a correction.
    model: str | None = Field(default=None, max_length=200)


class IssueInput(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=60000)
    labels: list[str] = Field(default_factory=list, max_length=20)
    launch: bool = False

    @field_validator("title")
    @classmethod
    def title_required(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("title is required")
        return value.strip()

    @field_validator("labels")
    @classmethod
    def clean_labels(cls, value: list[str]) -> list[str]:
        if any(len(label) > 100 or "," in label for label in value):
            raise ValueError("labels are at most 100 characters, without commas")
        return [label.strip() for label in value if label.strip()]


class SecretInput(BaseModel):
    name: str
    value: str = Field(min_length=1, max_length=16000)


class MicrosoftLogin(BaseModel, extra="forbid"):
    """Sign-in of a Microsoft 365 source with the user's account; its refresh token goes to `token_name`."""

    tenant: str = Field(default="organizations", max_length=100)
    client_id: str = Field(max_length=36)
    token_name: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")


class ExcelArea(BaseModel, extra="forbid"):
    """A local Excel file, and the table or sheet holding the tickets (empty: see excel_file.locate)."""

    path: str = Field(min_length=1, max_length=4096)
    table: str = Field(default="", max_length=255)
    header_row: int | None = Field(default=None, ge=1, le=1_048_576)  # Sheets only.


class ExcelAddition(BaseModel, extra="forbid"):
    role: Literal["id", "state", "labels"]
    name: str | None = Field(default=None, max_length=100)
    value: str | None = Field(default=None, max_length=200)


class ExcelColumns(ExcelArea):
    add: list[ExcelAddition] = Field(min_length=1, max_length=3)


class ExcelAsk(ExcelArea):
    agent: str = Field(default="claude", min_length=1)


class LayoutUpdate(BaseModel, extra="forbid"):
    """Widths are the list's percentage of the available split view."""

    sidebar_closed: bool | None = None
    theme: Literal["system", "light", "dark"] | None = None
    tickets: int | None = Field(default=None, ge=25, le=70)
    plans: int | None = Field(default=None, ge=25, le=70)
    executions: int | None = Field(default=None, ge=25, le=70)


def create_app(directory: Path, *, demo=False, token=None, factory=None, start_loop=True):
    access_token = token or secrets.token_urlsafe(32)
    store = Store(directory)

    @asynccontextmanager
    async def lifespan(app):
        from .demo import configure_demo

        instance = InstanceLock(directory / "service.lock")
        instance.acquire()
        orchestrator = None
        try:
            backend = await configure_demo(store) if demo else None
            orchestrator = factory(store) if factory else Orchestrator(store, demo=demo, backend=backend)
            app.state.orchestrator = orchestrator
            if start_loop:
                await orchestrator.start()
            else:
                await orchestrator.configure_sources()
            yield
        finally:
            try:
                if orchestrator:
                    await orchestrator.close()
            finally:
                store.close()
                instance.release()

    app = FastAPI(
        title="Dark Factory",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.access_token = access_token
    app.state.closing = False

    @app.middleware("http")
    async def local_security(request: Request, call_next):
        host = request.url.hostname
        if host not in {"127.0.0.1", "localhost", "[::1]", "::1", "testserver"}:
            return JSONResponse(
                {"error": {"code": "invalid_host", "message": "Local host required"}}, status_code=403
            )
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse(
                {"error": {"code": "invalid_origin", "message": "Same origin required"}}, status_code=403
            )
        if request.url.path.startswith("/api/"):
            supplied = request.headers.get("authorization", "").removeprefix(
                "Bearer "
            ) or request.cookies.get("df_session", "")
            if not hmac.compare_digest(supplied, access_token):
                return JSONResponse(
                    {"error": {"code": "unauthorized", "message": "Local authentication required"}},
                    status_code=401,
                )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; frame-src blob:; frame-ancestors 'none'; base-uri 'none'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(FactoryError)
    async def factory_error(request, exc):
        status = (
            404
            if exc.code.endswith("not_found")
            else 409
            if exc.code
            in {
                "runs_active",
                "run_active",
                "issue_ineligible",
                "approval_stale",
                "not_reviewable",
                "agents_busy",
            }
            else 400
        )
        return JSONResponse({"error": exc.public()}, status_code=status)

    @app.get("/health")
    async def health():
        return {"ok": True}

    @app.post("/api/v1/session")
    async def session():
        response = JSONResponse({"authenticated": True})
        response.set_cookie("df_session", access_token, httponly=True, samesite="strict", path="/")
        return response

    @app.get("/api/v1/state")
    async def state():
        return {**app.state.orchestrator.state(), "layout": store.layout()}

    @app.patch("/api/v1/layout")
    async def update_layout(value: LayoutUpdate):
        return store.update_layout(value.model_dump(exclude_none=True))

    def filter_by_source(items: list[dict], source_id: list[str] | None) -> list[dict]:
        if not source_id:
            return items
        wanted = {part.strip() for raw in source_id for part in raw.split(",") if part.strip()}
        if not wanted:
            return items
        return [
            item
            for item in items
            if wanted.intersection(
                item.get("source_ids") or ([item["source_id"]] if item.get("source_id") else [])
            )
        ]

    @app.get("/api/v1/issues")
    async def issues(source_id: list[str] | None = Query(default=None)):
        visible = [item for item in store.all("issues") if item.get("visible", True)]
        return filter_by_source(visible, source_id)

    @app.get("/api/v1/board/others")
    async def other_tickets(source_id: list[str] | None = Query(default=None)):
        return filter_by_source(app.state.orchestrator.other_tickets(), source_id)

    @app.post("/api/v1/sources/{source_id}/issues/{issue_id}/assign")
    async def assign_to_me(source_id: str, issue_id: str):
        return await app.state.orchestrator.assign_to_me(source_id, issue_id)

    @app.get("/api/v1/issues/{issue_id}")
    async def issue(issue_id: str):
        value = store.get("issues", issue_id)
        if not value:
            raise FactoryError("issue_not_found", "Unknown issue")
        return value

    @app.post("/api/v1/issues/{issue_id}/decision")
    async def decide(issue_id: str, decision: Decision):
        return await app.state.orchestrator.decide(
            issue_id,
            decision.action,
            decision.message,
            decision.model,
            workflow_id=decision.workflow_id,
        )

    @app.post("/api/v1/runs/{run_id}/steps/{step_id}/decision")
    async def decide_step(run_id: str, step_id: str, decision: StepDecision):
        return await app.state.orchestrator.decide_step(run_id, step_id, **decision.model_dump())

    @app.get("/api/v1/plans")
    async def plans(issue_id: str | None = None):
        return app.state.orchestrator.plan_history.list(issue_id)

    @app.get("/api/v1/plans/{plan_id}")
    async def plan(plan_id: str):
        return app.state.orchestrator.plan_history.with_events(plan_id)

    @app.get("/api/v1/profiles/{profile_id}/models")
    async def models(profile_id: str, refresh: bool = False):
        return await app.state.orchestrator.discover(profile_id, refresh)

    @app.get("/api/v1/sources/{source_id}/models")
    async def source_models(source_id: str, refresh: bool = False):
        """The models of the agent a source launches, for the launch and correction forms."""
        orchestrator = app.state.orchestrator
        source = next((s for s in orchestrator.settings.sources if s.id == source_id), None)
        if not source:
            raise FactoryError("source_not_found", "Unknown source")
        return await orchestrator.discover(source.profile, refresh)

    @app.get("/api/v1/runs")
    async def runs():
        return store.all("runs")

    @app.get("/api/v1/runs/{run_id}")
    async def run(run_id: str):
        value = store.run_with_events(run_id)
        if not value:
            raise FactoryError("run_not_found", "Unknown execution")
        if worktrees.has_worktree(value):
            value["worktree_targets"] = list(await asyncio.to_thread(worktrees.launchers))
        return value

    @app.post("/api/v1/runs/{run_id}/open-worktree", status_code=204)
    async def open_run_worktree(run_id: str, request: OpenWorktree):
        await worktrees.open_worktree(app.state.orchestrator, run_id, request.target)

    @app.get("/api/v1/runs/{run_id}/worktree-status")
    async def worktree_status(run_id: str):
        return await worktrees.worktree_status(app.state.orchestrator, run_id)

    @app.post("/api/v1/runs/{run_id}/refresh-worktree")
    async def refresh_worktree(run_id: str):
        return await worktrees.refresh_artifacts(app.state.orchestrator, run_id)

    @app.get("/api/v1/issues/{issue_id}/sessions")
    async def issue_sessions(issue_id: str):
        return sessions.list_sessions(app.state.orchestrator, issue_id)

    @app.post("/api/v1/runs/{run_id}/resume-session")
    async def resume_session(run_id: str, request: ResumeSession):
        return await sessions.prepare(app.state.orchestrator, run_id, request.target, request.step_id)

    @app.get("/api/v1/runs/{run_id}/documents/{key}")
    async def document(run_id: str, key: str, download: bool = False):
        from urllib.parse import quote

        item, files = documents.read(store, run_id, key)
        if not download:
            return {"files": files}
        filename, data = documents.download(item, files)
        return Response(
            data,
            media_type="application/octet-stream",
            headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe="")},
        )

    @app.get("/api/v1/runs/{run_id}/artifacts/{filename}")
    async def artifact(run_id: str, filename: str):
        if filename not in {"changes.patch", "changes.bundle", "manifest.json"} or not store.get(
            "runs", run_id
        ):
            raise FactoryError("artifact_not_found", "Unknown artifact")
        path = directory / "artifacts" / run_id / filename
        if not path.is_file():
            raise FactoryError("artifact_not_found", "Artifact is not available")
        return FileResponse(path, filename=filename, media_type="application/octet-stream")

    @app.post("/api/v1/runs/{run_id}/pull-request")
    async def pull_request(run_id: str):
        return await publish_pull_request(app.state.orchestrator, run_id)

    @app.get("/api/v1/runs/{run_id}/diff")
    async def diff(run_id: str):
        if not store.get("runs", run_id):
            raise FactoryError("run_not_found", "Unknown execution")
        path = directory / "artifacts" / run_id / "changes.patch"
        if not path.exists():
            return {"text": "", "truncated": False}
        with path.open("rb") as stream:
            data = stream.read(1024 * 1024 + 1)
        return {"text": data[: 1024 * 1024].decode(errors="replace"), "truncated": len(data) > 1024 * 1024}

    @app.post("/api/v1/refresh", status_code=202)
    async def refresh():
        for entry in app.state.orchestrator.sources.values():
            entry["next_poll"] = 0
        coalesced = app.state.orchestrator.wake.is_set()
        app.state.orchestrator.wake.set()
        return {"queued": True, "coalesced": coalesced, "operations": ["poll", "reconcile"]}

    @app.get("/api/v1/settings")
    async def settings():
        return app.state.orchestrator.settings

    @app.put("/api/v1/settings")
    async def save_settings(value: Settings):
        await app.state.orchestrator.save_settings(value)
        return value

    @app.get("/api/v1/workflow-prompts")
    async def workflow_prompts() -> dict[str, str]:
        return {
            source_id: entry["workflow"].prompt_template
            for source_id, entry in app.state.orchestrator.sources.items()
            if not entry["workflow"].error
        }

    @app.post("/api/v1/prompt-preview")
    async def prompt_preview(value: PromptPreview):
        # Only use sources already loaded by the application. Never open a path from the draft.
        entry = app.state.orchestrator.sources.get(value.source_id)
        if not entry or entry["workflow"].error:
            raise FactoryError("source_unavailable", "Vérifiez le fichier de la source sélectionnée.")
        workflow = entry["workflow"]
        issue = None
        if value.issue_id is not None:
            item = store.get("issues", value.issue_id)
            if not item or item.get("source_id") != value.source_id or not item.get("visible", True):
                raise FactoryError("issue_not_found", "Ticket indisponible pour cette source.")
            issue = item["issue"]
        profiles = {profile.id: profile for profile in value.draft.profiles}
        if value.profile_id is not None:
            profile = profiles.get(value.profile_id)
            if profile is None:
                raise FactoryError("profile_not_found", "Profil indisponible.")
            parts = workflow.profile_parts(
                issue, None, prompt=profile.prompt, inherit_prompt=profile.inherit_prompt
            )
            return [{"profile": profile.id, "parts": parts}]

        previews = []
        view = dict(issue=issue, ticket=issue, attempt=None)
        for flow in value.draft.workflows.values():
            for name, node in flow.steps.items():
                if node.type != "acp":
                    continue
                parts, deferred = acp_parts(
                    node, dict(workflow=workflow, profiles=profiles), view, preview=True
                )
                previews.append(
                    dict(workflow=flow.id, step=name, profile=node.profile, parts=parts, deferred=deferred)
                )
        return previews

    @app.post("/api/v1/secrets", status_code=204)
    async def save_secret(value: SecretInput):
        orchestrator = app.state.orchestrator
        async with orchestrator.lock:
            orchestrator.secrets.save(value.name, value.value)
            store.add_secret_name(value.name)
            # HTTP adapters cache credentials. Rebuild them at the next reconciliation
            # so pending tag cleanup can use a replacement token without restarting.
            for entry in orchestrator.sources.values():
                tracker = entry["workflow"].config.tracker
                if tracker.provider.get("token_ref") == f"keyring:{value.name}":
                    entry["adapter_hash"] = None
        orchestrator.wake.set()

    @app.get("/api/v1/secrets")
    async def list_secrets():
        """Names only, with whether the vault still holds them; values never leave the vault."""
        orchestrator = app.state.orchestrator
        used = {}
        for key, entry in orchestrator.sources.items():
            ref = entry["workflow"].config.tracker.provider.get("token_ref", "")
            if ref.startswith("keyring:"):
                used.setdefault(ref.removeprefix("keyring:"), []).append(key)
        names = sorted({*store.secret_names(), *used})
        secrets_found = await asyncio.gather(
            *(asyncio.to_thread(orchestrator.secrets.exists, n) for n in names)
        )
        return [
            {"name": name, "exists": found, "sources": used.get(name, [])}
            for name, found in zip(names, secrets_found, strict=True)
        ]

    # Device codes stay on the server: the page only gets the code to type and an opaque ID.
    logins: dict[str, dict] = {}

    @app.post("/api/v1/microsoft/login")
    async def microsoft_login(value: MicrosoftLogin):
        if app.state.orchestrator.demo:
            raise FactoryError("demo_disabled", "Sources cannot be added in demonstration mode")
        started = await microsoft.start_device_login(value.tenant, value.client_id)
        for key in [k for k, v in logins.items() if v["expires_at"] < time.monotonic()]:
            del logins[key]
        login_id = secrets.token_urlsafe(16)
        logins[login_id] = {
            **value.model_dump(),
            "device_code": started.pop("device_code"),
            "expires_at": time.monotonic() + started["expires_in"],
        }
        return {"login_id": login_id, **started}

    @app.post("/api/v1/microsoft/login/{login_id}")
    async def microsoft_login_poll(login_id: str):
        """One poll of a sign-in: pending, slow_down, done (secret saved), expired or denied."""
        login = logins.get(login_id)
        if login is None or login["expires_at"] < time.monotonic():
            logins.pop(login_id, None)
            return {"status": "expired"}
        result = await microsoft.poll_device_login(login["tenant"], login["client_id"], login["device_code"])
        if result["status"] == "done":
            app.state.orchestrator.secrets.save(login["token_name"], result["refresh_token"])
            store.add_secret_name(login["token_name"])
        if result["status"] in {"done", "expired", "denied"}:
            logins.pop(login_id, None)
        return {"status": result["status"]}

    @app.get("/api/v1/secrets/{name}")
    async def secret_status(name: str):
        if not SECRET_NAME.fullmatch(name):
            raise FactoryError("invalid_secret", "Secret name is invalid")
        return {"name": name, "exists": await asyncio.to_thread(app.state.orchestrator.secrets.exists, name)}

    @app.get("/api/v1/sources")
    async def list_sources():
        return app.state.orchestrator.state()["sources"]

    @app.post("/api/v1/sources/excel/preview")
    async def excel_preview(value: ExcelArea):
        """Header, sample rows and suggested columns of a local Excel file. Reads only."""
        return await asyncio.to_thread(excel_setup.preview, value.path, value.table, value.header_row)

    @app.post("/api/v1/sources/excel/columns")
    async def excel_add_columns(value: ExcelColumns):
        """Adds columns to the file, on the operator's confirmation, after a backup copy."""
        if app.state.orchestrator.demo:
            raise FactoryError("demo_disabled", "Files are not modified in demonstration mode")
        result = await asyncio.to_thread(
            excel_setup.add_columns,
            value.path,
            value.table,
            [item.model_dump() for item in value.add],
            directory / "excel-backups",
            value.header_row,
        )
        return {
            **result,
            "preview": await asyncio.to_thread(
                excel_setup.preview, value.path, value.table, value.header_row
            ),
        }

    @app.post("/api/v1/sources/excel/agent")
    async def excel_ask_agent(value: ExcelAsk):
        """The agent's suggestions for the columns: it sees the header and ten rows, and no tool."""
        orchestrator = app.state.orchestrator
        name, header, rows = await asyncio.to_thread(
            excel_setup.sample, value.path, value.table, value.header_row
        )
        if not header:
            raise FactoryError("tracker_payload_error", "The file has no header row")
        profile = source_profile(orchestrator.settings, value.agent)
        answer = await orchestrator.ask(profile, excel_setup.agent_prompt(header, rows, name))
        return excel_setup.parse_agent_answer(answer, header)

    @app.post("/api/v1/sources/check")
    async def check_new_source(draft: SourceDraft):
        orchestrator = app.state.orchestrator
        draft.resolve_profile(orchestrator.settings)
        return await check_source(draft, orchestrator.secrets)

    @app.post("/api/v1/sources")
    async def add_source(draft: SourceDraft):
        return await create_source(draft, app.state.orchestrator, directory)

    @app.patch("/api/v1/sources/{source_id}")
    async def patch_source(source_id: str, value: SourceUpdate):
        return await update_source(source_id, value, app.state.orchestrator)

    @app.post("/api/v1/sources/{source_id}/issues", status_code=201)
    async def create_issue(source_id: str, value: IssueInput):
        return await app.state.orchestrator.create_issue(
            source_id, value.title, value.description, value.labels, launch=value.launch
        )

    @app.post("/api/v1/doctor")
    async def doctor():
        try:
            return await app.state.orchestrator.doctor()
        except FactoryError as exc:
            return {"ready": False, "error": exc.public()}

    @app.get("/api/v1/profiles/{profile_id}/authentication")
    async def profile_authentication(profile_id: str):
        return await app.state.orchestrator.authentication(profile_id)

    @app.get("/api/v1/sources/{source_id}/authentication")
    async def source_authentication(source_id: str):
        orchestrator = app.state.orchestrator
        source = next((s for s in orchestrator.settings.sources if s.id == source_id), None)
        if source is None:
            raise FactoryError("source_not_found", "Unknown source")
        return await orchestrator.authentication(source.profile)

    @app.get("/api/v1/connections/{source_id}/boards")
    async def boards(source_id: str):
        entry = app.state.orchestrator.sources.get(source_id)
        if not entry:
            raise FactoryError("source_not_found", "Source configuration is not available")
        return {"user": await entry["adapter"].current_user(), "boards": await entry["adapter"].boards()}

    @app.get("/api/v1/events")
    async def events(request: Request, after: int = 0):
        try:
            after = max(after, int(request.headers.get("last-event-id", "0")))
        except ValueError:
            after = 0

        async def stream():
            cursor = after
            while not app.state.closing and not await request.is_disconnected():
                values = store.events(cursor)
                for event in values:
                    cursor = event["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(event)}\n\n"
                if not values:
                    yield ": heartbeat\n\n"
                await asyncio.sleep(0.75)

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    # Recommended Symphony issue-identifier route, registered after reserved API resources.
    @app.get("/api/v1/{identifier}")
    async def legacy_issue(identifier: str):
        value = next((x for x in store.all("issues") if x["issue"]["identifier"] == identifier), None)
        if not value:
            raise FactoryError("issue_not_found", "Unknown issue")
        return value

    assets = Path(__file__).parent / "static"
    if assets.is_dir():
        app.mount("/", StaticFiles(directory=assets, html=True), name="frontend")
    else:

        @app.get("/")
        async def missing_frontend():
            return HTMLResponse(
                "<h1>Dark Factory</h1><p>Build the frontend: npm ci and npm run build in frontend/.</p>"
            )

    return app
