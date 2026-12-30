from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import logging
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

from acp import RequestError

from . import automation, documents, skills, worktrees
from .agent_auth import authentication, authentication_checks
from .agents import ACPSession, ask_agent, discover_models
from .config import Workflow, normalize
from .domain import FactoryError, Issue, Settings, Workspace, check_model, digest, now, workspace_key
from .execution import build_backend, source_sha
from .plans import Planner, validated_content
from .runtime.container_ops import approval_snapshot
from .secrets import Secrets
from .store import RUN_EVENT_LIMIT, Store
from .trackers import build_tracker, write_checks
from .workflow_engine import execute_workflow

log = logging.getLogger(__name__)


class Orchestrator:
    def __init__(
        self,
        store: Store,
        secrets=None,
        *,
        demo=False,
        backend=None,
        tracker_factory=None,
        session_factory=ACPSession,
    ):
        self.store, self.secrets, self.demo = store, secrets or Secrets(), demo
        self.settings = store.settings()
        self.namespace = digest(str(store.directory.resolve()))[:16]
        self.injected_backend = backend is not None
        self.backend = backend or build_backend(self.settings, store.directory)
        self.backends = {self.execution_mode: self.backend}
        self.tracker_factory = tracker_factory or (lambda cfg: build_tracker(cfg, self.secrets, demo=demo))
        self.session_factory = session_factory
        self.lock = asyncio.Lock()
        self.sources = {}
        self.running = {}
        self.capacity = asyncio.Condition(self.lock)
        self.approvals = {}
        self.paused = set()
        self.cancel_reasons = {}
        self.wake = asyncio.Event()
        self.task = None
        self.stopping = False
        self.reaped = False
        self.runtime_lock = asyncio.Lock()
        self.last_error = None
        self.source_errors = {}
        self.next_source_load = 0
        self.planner = Planner(self)

    @property
    def execution_mode(self):
        return getattr(self.backend, "mode", "demo" if self.demo else self.settings.execution_mode)

    def run_mode(self, run):
        """Execution mode a run was approved with.

        Runs stored before the field existed were demo or Podman runs.
        """
        return run.get("execution_mode", "demo" if self.demo else "podman")

    def backend_for(self, run):
        mode = self.run_mode(run)
        if mode not in self.backends:
            self.backends[mode] = build_backend(
                self.settings.model_copy(update={"execution_mode": mode}), self.store.directory
            )
        return self.backends[mode]

    async def emit(self, event):
        try:
            self.store.event(event)
            log.info(event.get("event", "update"), extra={"context": event})
        except Exception:
            log.exception("Observability sink failed")

    def profile(self, source):
        profile = next((p for p in self.settings.profiles if p.id == source.profile), None)
        if not profile:
            raise FactoryError("profile_not_found", f"Unknown agent profile: {source.profile}")
        return profile

    def profile_by_id(self, profile_id):
        profile = next((p for p in self.settings.profiles if p.id == profile_id), None)
        if not profile:
            raise FactoryError("profile_not_found", f"Unknown agent profile: {profile_id}")
        return profile

    def announced_models(self, profile):
        """What the agent last announced, unless its command changed since."""
        cached = self.store.agent_models(profile.id)
        if cached and cached.get("command_hash") == digest(profile.command):
            return cached
        return None

    def remember_models(self, profile, announced):
        value = {
            "command_hash": digest(profile.command),
            "acp": announced is not None,
            "option_id": announced[0] if announced else None,
            "models": announced[1] if announced else [],
            "current": announced[2] if announced else None,
            "discovered_at": now(),
        }
        self.store.save_agent_models(profile.id, value)
        return value

    def models_view(self, profile, cached, error=None):
        announced = [m for m in (cached or {}).get("models", [])]
        names = {m["id"]: m["name"] for m in announced}
        ids = list(dict.fromkeys([*profile.models, *names]))
        return {
            "profile_id": profile.id,
            "default_model": profile.default_model,
            "models": [
                {"id": i, "name": names.get(i, i), "declared": i in profile.models, "announced": i in names}
                for i in ids
            ],
            # How a model is passed: argument, acp, none (cannot change), or unknown (not discovered yet).
            "selection": "argument"
            if profile.model_arg
            else "unknown"
            if cached is None
            else "acp"
            if cached["acp"]
            else "none",
            "agent_default": (cached or {}).get("current"),
            "discovered_at": (cached or {}).get("discovered_at"),
            "error": error,
        }

    def discovery_command(self, profile, directory):
        if self.execution_mode == "demo":
            if getattr(sys, "frozen", False):
                return [str(Path(sys.executable).with_name("DarkFactoryCLI.exe")), "--demo-agent", directory]
            return [sys.executable, "-m", "dark_factory.demo_agent", directory]
        if self.execution_mode == "local":
            from .local import local_environment

            executable = shutil.which(profile.command[0], path=local_environment().get("PATH"))
            if not executable:
                raise FactoryError("agent_not_found", "Local executable is missing; run doctor")
            return [executable, *profile.command[1:]]
        # Podman agents only announce their models during a run.
        return None

    async def discover(self, profile_id, refresh=False):
        """Declared models plus those the agent announces, discovered once then cached."""
        profile = self.profile_by_id(profile_id)
        cached = self.announced_models(profile)
        if cached is not None and not refresh:
            return self.models_view(profile, cached)
        try:
            from .local import local_environment

            with tempfile.TemporaryDirectory(prefix="df-models-") as directory:
                command = self.discovery_command(profile, directory)
                if command is None:
                    return self.models_view(profile, cached)
                env = (
                    {}
                    if self.execution_mode == "demo"
                    else {key: self.secrets.resolve(ref) for key, ref in profile.secret_env.items()}
                )
                announced = await discover_models(command, local_environment(env), directory, 30)
            return self.models_view(profile, self.remember_models(profile, announced))
        except FileNotFoundError:
            error = {"code": "agent_not_found", "message": "Agent executable is missing", "retryable": False}
        except Exception as exc:
            error = safe_error(exc)
        return self.models_view(profile, cached, error)

    async def ask(self, profile, prompt, timeout=180):
        """One tool-less question to a profile's agent, for setup help. Local and demo modes only."""
        from .local import local_environment

        with tempfile.TemporaryDirectory(prefix="df-ask-") as directory:
            command = self.discovery_command(profile, directory)
            if command is None:
                raise FactoryError("ask_unavailable", "Asking the agent needs the local execution mode")
            env = (
                {}
                if self.execution_mode == "demo"
                else {key: self.secrets.resolve(ref) for key, ref in profile.secret_env.items()}
            )
            try:
                return await ask_agent(command, local_environment(env), directory, prompt, timeout)
            except FileNotFoundError as exc:
                raise FactoryError("agent_not_found", "Agent executable is missing") from exc

    async def discover_before_launch(self, issue_id, model, *, continues=False):
        """Learn the agent's models before a launch that sets one, so a refusal comes before it starts.

        Runs outside the orchestration lock: starting the agent can take a few seconds.
        """
        item = self.store.get("issues", issue_id)
        source = next((s for s in self.settings.sources if item and s.id == item.get("source_id")), None)
        profile = next((p for p in self.settings.profiles if source and p.id == source.profile), None)
        previous = self.store.get("runs", item.get("run_id") or "") if item else None
        if continues and previous and previous.get("profile_id"):
            profile = self.profile_by_id(previous["profile_id"])
        if not profile or profile.model_arg or self.announced_models(profile) is not None:
            return
        if model or profile.default_model or (previous or {}).get("model"):
            await self.discover(profile.id)

    def check_model(self, profile, model):
        """Refuse before launch a model the agent cannot be given."""
        try:
            check_model(model)
        except ValueError as exc:
            raise FactoryError("invalid_model", "Model names use letters, digits and . _ : / @ + -") from exc
        if profile.model_arg:
            return
        cached = self.announced_models(profile)
        if cached is None:
            # Unknown yet: the session checks the agent's options when it starts.
            return
        if not cached["acp"]:
            raise FactoryError(
                "model_unsupported",
                f"The agent {profile.id} cannot change models: declare model_arg in its profile",
            )
        if cached["models"] and model not in {m["id"] for m in cached["models"]}:
            raise FactoryError(
                "model_unsupported", f"The agent {profile.id} does not offer the model {model}"
            )

    async def configure_sources(self):
        for item in self.sources.values():
            await item["adapter"].close()
        self.sources = {}
        self.source_errors = {}
        for source in self.settings.sources:
            await self.load_source(source)

    async def load_source(self, source):
        try:
            workflow = Workflow(Path(source.workflow))
            adapter = self.tracker_factory(workflow.config.tracker)
            self.profile(source)
            self.sources[source.id] = {
                "source": source,
                "workflow": workflow,
                "adapter": adapter,
                "next_poll": 0.0,
                "error": None,
                "user": None,
                "adapter_hash": workflow.hash,
                "other_issues": {},
            }
            self.source_errors.pop(source.id, None)
        except Exception as exc:
            self.source_errors[source.id] = safe_error(exc)
            await self.emit(
                {"event": "source_error", "source_id": source.id, "error": self.source_errors[source.id]}
            )

    async def start(self):
        interrupted = False
        for run in self.store.find("runs", "status", {"running", "queued", "retrying"}):
            if run["status"] in {"running", "queued", "retrying"}:
                interrupted = True
                self.store.interrupt_steps(run["id"])
                run.pop("active_step", None)
                run.pop("waiting_step", None)
                run.pop("waiting_status", None)
                run.update(
                    status="interrupted",
                    finished_at=now(),
                    error={
                        "code": "host_restarted",
                        "message": "Previous execution was interrupted. Resume explicitly.",
                    },
                )
                self.store.put("runs", run["id"], run)
                item = self.store.get("issues", run["issue_id"])
                if item and item.get("run_id") == run["id"]:
                    item["status"] = "interrupted"
                    self.store.put("issues", item["id"], item)
        self.planner.recover()
        if interrupted:
            try:
                await asyncio.wait_for(self.backend.reap(), timeout=5)
                self.reaped = True
            except Exception:
                await self.emit({"event": "orphan_cleanup_required"})
        await self.configure_sources()
        self.task = asyncio.create_task(self.loop())

    async def close(self):
        self.stopping = True
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
        async with self.lock:
            for run_id, task in self.running.items():
                self.cancel_reasons[run_id] = "host_shutdown"
                task.cancel()
        await asyncio.gather(*list(self.running.values()), return_exceptions=True)
        await self.planner.close()
        for item in self.sources.values():
            await item["adapter"].close()

    async def save_settings(self, settings: Settings):
        async with self.lock:
            if self.running or self.planner.tasks:
                raise FactoryError("runs_active", "Stop active runs before changing connections")
            settings.validate_skills()
            definitions = settings.workflows
            for source in settings.sources:
                if not source.launch_rules:
                    continue
                workflow = Workflow(Path(source.workflow))
                adapter = self.tracker_factory(workflow.config.tracker) if source.launch_rules else None
                try:
                    if adapter and workflow.config.tracker.kind == "gitlab":
                        await adapter.scope()
                    automation.validate_rules(
                        source, workflow.config.tracker, settings.profiles, adapter, definitions
                    )
                finally:
                    if adapter:
                        await adapter.close()
            self.settings = settings
            self.store.save_settings(settings)
            if not self.injected_backend:
                self.backend = build_backend(settings, self.store.directory)
                self.backends = {self.execution_mode: self.backend}
                self.reaped = False
            await self.configure_sources()
        self.wake.set()

    async def update_source_color(self, source_id: str, color: str | None) -> Settings:
        async with self.lock:
            index = next(
                (i for i, source in enumerate(self.settings.sources) if source.id == source_id), None
            )
            if index is None:
                raise FactoryError("source_not_found", f"Unknown source: {source_id}")
            sources = list(self.settings.sources)
            updated_source = sources[index].model_copy(update={"color": color})
            sources[index] = updated_source
            self.settings = self.settings.model_copy(update={"sources": sources})
            self.store.save_settings(self.settings)
            if source_id in self.sources:
                self.sources[source_id]["source"] = updated_source
            await self.emit({"event": "source_updated", "source_id": source_id, "color": color})
            return self.settings

    async def loop(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = safe_error(exc)
                await self.emit({"event": "orchestrator_error", "error": self.last_error})
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=0.5)
            except TimeoutError:
                pass
            self.wake.clear()

    async def tick(self, *, force=False):
        async with self.lock:
            if force or time.monotonic() >= self.next_source_load:
                for source in self.settings.sources:
                    if source.id not in self.sources:
                        await self.load_source(source)
                self.next_source_load = time.monotonic() + 10
            for source_id, entry in list(self.sources.items()):
                workflow = entry["workflow"]
                changed = workflow.reload()
                if changed or entry["adapter_hash"] != workflow.hash:
                    entry["other_issues"] = {}
                    # In-flight workers use their captured config/profile. Reconciliation uses current policy.
                    previous = entry["adapter"]
                    try:
                        entry["adapter"] = self.tracker_factory(workflow.config.tracker)
                        entry["adapter_hash"] = workflow.hash
                        await previous.close()
                        entry["error"] = None
                    except Exception as exc:
                        entry["error"] = safe_error(exc)
                    entry["next_poll"] = 0
                    await self.emit({"event": "workflow_reloaded", "source_id": source_id})
                if entry["adapter_hash"] != workflow.hash:
                    continue
                if force or time.monotonic() >= entry["next_poll"]:
                    await self.poll(source_id, entry)
                    entry["next_poll"] = time.monotonic() + max(
                        workflow.config.polling.interval_ms / 1000, entry.pop("retry_after", 0)
                    )
            await automation.cleanup_tags(self)
            await self.auto_approve()
            await self.dispatch()

    async def poll(self, source_id, entry):
        adapter, workflow = entry["adapter"], entry["workflow"]
        try:
            if hasattr(adapter, "refresh_scope"):
                adapter.refresh_scope()
            entry["user"] = await adapter.current_user()
            tracked = [item for item in self.store.all("issues") if source_id in item.get("source_ids", [])]
            if tracked:
                refreshed = {i.id: i for i in await adapter.fetch_issues_by_ids([i["id"] for i in tracked])}
                for item in tracked:
                    issue = refreshed.get(item["id"])
                    if issue:
                        await self.observe(issue, source_id)
                    else:
                        item.update(visible=False, eligible=False)
                        self.store.put("issues", item["id"], item)
                        await self.cancel_issue(item, "no_longer_visible")
            # Invalid YAML blocks dispatch but leaves reconciliation on the last good policy.
            if workflow.error:
                entry["error"] = workflow.error
                return
            candidates = await adapter.fetch_issues_by_states(workflow.config.tracker.active_states)
            # Board previews never enter reconciliation, planning or the personal MCP feed.
            others = {}
            for issue in candidates:
                if issue.assignee_id == entry["user"]["id"]:
                    await self.observe(issue, source_id)
                else:
                    others[issue.id] = issue
            changed = others != entry["other_issues"]
            entry["other_issues"] = others
            entry["error"] = None
            if changed:
                await self.emit({"event": "board_updated", "source_id": source_id})
        except Exception as exc:
            entry["error"] = safe_error(exc)
            entry["retry_after"] = getattr(exc, "retry_after", 0)
            await self.emit({"event": "tracker_error", "source_id": source_id, "error": entry["error"]})

    def other_tickets(self):
        previews = {}
        for source_id, entry in self.sources.items():
            if entry["error"] or entry["workflow"].error:
                continue
            for issue in entry["other_issues"].values():
                if issue.id in previews:
                    previews[issue.id]["source_ids"].append(source_id)
                    continue
                previews[issue.id] = {
                    "id": issue.id,
                    "source_id": source_id,
                    "source_ids": [source_id],
                    "issue": issue.model_dump(mode="json"),
                    "assignment": "unassigned" if issue.unassigned else "other",
                    "status": "detected",
                    "run_id": None,
                    "eligible": False,
                }
        return list(previews.values())

    async def assign_to_me(self, source_id, issue_id):
        async with self.lock:
            entry = self.sources.get(source_id)
            if not entry or issue_id not in entry["other_issues"]:
                raise FactoryError("issue_not_found", "Ticket absent du tableau. Actualisez la liste.")
            workflow, adapter = entry["workflow"], entry["adapter"]
            workflow.reload()
            if entry["error"] or workflow.error or workflow.hash != entry["adapter_hash"]:
                raise FactoryError("source_unavailable", "Vérifiez la source puis actualisez le tableau.")
            if not entry["other_issues"][issue_id].unassigned or not hasattr(adapter, "assign_to_me"):
                raise FactoryError("issue_ineligible", "Ce ticket ne peut pas vous être attribué.")
            adapter.refresh_scope()
            current = await adapter.fetch_issues_by_ids([issue_id])
            if (
                not current
                or current[0].id != issue_id
                or not current[0].unassigned
                or current[0].state.lower() not in normalize(workflow.config.tracker.active_states)
                or workflow.terminal(current[0])
            ):
                entry["next_poll"] = 0
                self.wake.set()
                raise FactoryError(
                    "issue_ineligible", "Ce ticket n’est plus disponible. Actualisez le tableau."
                )
            assigned = await adapter.assign_to_me(current[0])
            await self.observe(assigned, source_id)
            del entry["other_issues"][issue_id]
            await self.emit({"event": "issue_assigned", "source_id": source_id, "issue_id": issue_id})
            return self.store.get("issues", issue_id)

    async def observe(self, issue: Issue, source_id):
        entry = self.sources[source_id]
        workflow = entry["workflow"]
        item = self.store.get("issues", issue.id)
        if not item:
            item = {
                "id": issue.id,
                "source_id": source_id,
                "source_ids": [source_id],
                "status": "detected",
                "run_id": None,
                "decision_fingerprint": None,
                "visible": True,
            }
        elif source_id not in item["source_ids"]:
            item["source_ids"].append(source_id)
        if item["status"] == "ignored":
            item["auto_ignored"] = True  # Preserve historical human decisions across close/reopen cycles.
        routes = [self.sources[s]["source"] for s in item["source_ids"] if s in self.sources]
        conflict = (
            len(
                {
                    (
                        str(Path(s.repository).resolve()),
                        str(Path(s.workflow).resolve()),
                        s.profile,
                        tuple((rule.tag, rule.profile) for rule in s.launch_rules),
                    )
                    for s in routes
                }
            )
            > 1
        )
        item.update(
            issue=issue.model_dump(mode="json"),
            eligible=workflow.eligible(issue) and not conflict,
            routing_conflict=conflict,
            visible=issue.assignee_id == (entry.get("user") or {}).get("id"),
        )
        if item["status"] in {"reviewed", "detected", "stale", "completed"} and (
            item.get("decision_fingerprint") != issue.fingerprint()
        ):
            item["status"] = "detected"
        # A ticket closed on the board (merged pull request, manual close) is done, not to examine.
        # Active work is canceled below as no longer eligible, then completed on a later poll.
        if workflow.terminal(issue) and item["status"] not in {"queued", "running", "retrying"}:
            item["status"] = "completed"
        if item["status"] in {"queued", "retrying"}:
            run = self.store.get("runs", item["run_id"])
            if run and not self.approval_matches(run, issue):
                run.update(
                    status="stale", error={"code": "approval_stale", "message": "Task context changed"}
                )
                self.store.put("runs", run["id"], run)
                item["status"] = "stale"
        active = item["status"] in {"queued", "running", "retrying"}
        if not active:
            self.store.confirm_tag_absence(source_id, issue.id, issue.labels)
        self.store.put("issues", issue.id, item)
        await self.planner.observe(issue)
        if not item["eligible"]:
            await self.cancel_issue(item, "eligibility_changed")
        if workflow.terminal(issue) and item.get("run_id") not in self.running:
            for candidate in self.store.find("runs", "issue_id", [issue.id]):
                # All attempts for this ticket are eligible, including superseded workspaces.
                run = self.store.get("runs", candidate["id"])
                if (
                    run["issue_id"] == issue.id
                    and run.get("workspace")
                    and self.run_mode(run) == self.execution_mode
                    and (run.get("artifacts") or run.get("execution_mode") == "local")
                ):
                    await self.cleanup_terminal(run)

    def approval_matches(self, run, issue):
        entry = self.sources.get(run["source_id"])
        if not entry or entry["workflow"].error:
            return False
        try:
            profile = self.run_profile(run, entry)
            if run.get("workflow_id") and run["definition_hash"] != definition_hash(
                self.settings, run["workflow_id"]
            ):
                return False
            if run.get("skill_hashes", {}) != skills.fingerprints(
                self.settings, profile, run.get("workflow_id")
            ):
                return False
        except FactoryError:
            return False
        if run.get("trigger") == "auto" and entry["source"].matching_auto_approve_label(issue.labels) is None:
            return False
        if run.get("trigger") == "auto":
            try:
                automation.validate_rules(
                    entry["source"],
                    entry["workflow"].config.tracker,
                    self.settings.profiles,
                    entry["adapter"],
                    self.settings.workflows,
                )
                selected, _ = entry["source"].resolve_launch(issue.labels)
                if selected != launch_target(run, entry["source"]):
                    return False
                if automation.latest_plan(self, issue) != run.get("plan_id"):
                    return False
            except FactoryError:
                return False
        return (
            self.run_mode(run) == self.execution_mode
            and run["issue_fingerprint"] == issue.fingerprint()
            and run["workflow_hash"] == entry["workflow"].hash
            and run["routing_hash"] == routing_hash(entry["source"])
            and run["profile_hash"] == approval_profile_hash(profile, run.get("model"))
            and self.planner.matches(run)
        )

    def run_profile(self, run, entry=None):
        entry = entry or self.sources[run["source_id"]]
        return self.profile_by_id(run.get("profile_id") or entry["source"].profile)

    async def _queue_run_locked(
        self,
        item: dict,
        action: str,
        message="",
        model=None,
        *,
        plan_id=None,
        trigger="manual",
        trigger_label: str | None = None,
        profile_id: str | None = None,
        workflow_id: str | None = None,
    ):
        issue_id = item["id"]
        if item["status"] in {"queued", "running", "retrying"}:
            return self.store.get("runs", item["run_id"])
        entry = self.sources.get(item["source_id"])
        if not entry:
            raise FactoryError("source_unavailable", "Source configuration is not available")
        entry["workflow"].reload()
        if entry["workflow"].error:
            raise FactoryError("workflow_invalid", "Fix the workflow before launching")
        current = await entry["adapter"].fetch_issues_by_ids([issue_id])
        if not current or not entry["workflow"].eligible(current[0]) or item.get("routing_conflict"):
            raise FactoryError("issue_ineligible", "Issue is no longer eligible")
        issue = current[0]
        source, workflow = entry["source"], entry["workflow"]
        trigger_labels = []
        if trigger == "auto":
            automation.validate_rules(
                source,
                workflow.config.tracker,
                self.settings.profiles,
                entry["adapter"],
                self.settings.workflows,
            )
            if issue.assignee_id != (entry.get("user") or {}).get("id"):
                raise FactoryError("issue_ineligible", "Issue is no longer assigned to you")
            trigger_label = source.matching_auto_approve_label(issue.labels)
            if trigger_label is None:
                raise FactoryError("issue_ineligible", "Issue no longer carries an auto-approve label")
            profile_id, trigger_labels = source.resolve_launch(issue.labels)
            if (
                profile_id.startswith("workflow:")
                and profile_id.removeprefix("workflow:") in self.settings.workflows
            ):
                workflow_id, profile_id = profile_id.removeprefix("workflow:"), None
            if self.store.consumed_tags(source.id, issue.id) & set(trigger_labels):
                raise FactoryError("auto_launch_consumed", "Ces tags ont déjà déclenché une exécution.")
            plan_id = automation.latest_plan(self, issue)
        previous = self.store.get("runs", item.get("run_id") or "")
        if previous and action in {"resume", "correct"}:
            profile_id = previous.get("profile_id") or source.profile
            workflow_id = previous.get("workflow_id")
        profile = self.profile_by_id(profile_id or source.profile)
        resolved_image = (
            await self.backend.resolve_image(profile.image)
            if hasattr(self.backend, "resolve_image")
            else profile.image
        )
        flow_fields = {}
        if workflow_id is not None:
            if model:
                raise FactoryError("invalid_model", "Workflow steps use their own profile models")
            fingerprint = definition_hash(self.settings, workflow_id)
            definition = self.settings.workflows[workflow_id]
            images = {}
            for node in definition.steps.values():
                if node.profile and node.profile not in images:
                    agent = self.profile_by_id(node.profile)
                    if agent.default_model:
                        self.check_model(agent, agent.default_model)
                    images[node.profile] = (
                        await self.backend.resolve_image(agent.image)
                        if hasattr(self.backend, "resolve_image")
                        else agent.image
                    )
            flow_fields = dict(workflow_id=workflow_id, definition_hash=fingerprint, images=images)
        sha = None
        # A launch with a plan records which text was approved; a correction/resume keeps it.
        plan_fields = {}
        if action == "approve" and plan_id:
            plan, content = self.planner.approved(plan_id, issue.id)
            plan_fields = {
                "plan_id": plan["id"],
                "plan_version": plan["validated_version"],
                "plan_hash": digest(content),
            }
        elif previous and action in {"resume", "correct"} and previous.get("plan_id"):
            if not self.planner.matches(previous):
                raise FactoryError(
                    "plan_changed",
                    "The plan changed since this run: launch again with the validated plan",
                )
            plan_fields = {k: previous[k] for k in ("plan_id", "plan_version", "plan_hash")}
        # A correction/resume keeps its approved baseline and persistent workspace.
        if previous and action in {"resume", "correct"}:
            if self.run_mode(previous) != self.execution_mode:
                raise FactoryError(
                    "execution_mode_changed",
                    "Start a new run in the current mode; old results are preserved",
                )
            if previous.get("workspace_removed"):
                raise FactoryError("workspace_removed", "The workspace was cleaned up; start a new run")
            sha = previous["base_sha"]
        model = (model or "").strip() or None
        if model is None and previous and action in {"resume", "correct"}:
            model = previous.get("model")
        model = None if workflow_id else model or profile.default_model
        if model:
            self.check_model(profile, model)
        run_id = uuid.uuid4().hex
        key = (
            previous["workspace_key"]
            if previous and action in {"resume", "correct"}
            else workspace_key(issue.identifier[:50] + "-" + run_id)
        )
        run = {
            "id": run_id,
            "issue_id": issue.id,
            "source_id": source.id,
            "execution_mode": self.execution_mode,
            "status": "queued",
            "issue_fingerprint": issue.fingerprint(),
            "workflow_hash": workflow.hash,
            "routing_hash": routing_hash(source),
            # The model is part of the approval: another model is another run.
            "skill_hashes": skills.fingerprints(self.settings, profile, workflow_id),
            "profile_hash": approval_profile_hash(profile, model),
            "profile_id": profile.id,
            "agent_command": list(profile.command),
            "model": model,
            "base_sha": sha,
            "workspace_key": key,
            "approved_at": now(),
            "attempt": 0,
            "due_at": 0,
            "resolved_image": resolved_image,
            "started_at": None,
            "finished_at": None,
            "error": None,
            "session_id": None,
            "final_message": "",
            "tokens": None,
            "turn_count": 0,
            "correction": message[:20000],
            "artifacts": None,
            "workspace": None,
            "validations": [],
            # A correction/resume continues this run: its history is given back to the agent.
            "previous_run_id": previous["id"] if previous and action in {"resume", "correct"} else None,
            "trigger": trigger,
            "trigger_label": trigger_label if trigger == "auto" else None,
            "trigger_labels": trigger_labels,
            "auto_origin": trigger == "auto"
            or bool(
                previous
                and action in {"resume", "correct"}
                and (previous.get("trigger") == "auto" or previous.get("auto_origin"))
            ),
            **plan_fields,
            **flow_fields,
        }
        item.update(
            issue=issue.model_dump(mode="json"),
            status="queued",
            run_id=run_id,
            decision_fingerprint=issue.fingerprint(),
        )
        item.pop("auto_launch_status", None)
        item.pop("auto_ignored", None)
        self.store.queue_run(run, item)
        if trigger == "auto":
            self.store.add_run_event(run_id, {"event": "auto_approved", "label": trigger_label})
        if trigger == "auto":
            await self.emit(
                {
                    "event": "auto_approved",
                    "issue_id": issue_id,
                    "run_id": run_id,
                    "label": trigger_label,
                }
            )
        else:
            await self.emit(
                {"event": "approved", "issue_id": issue_id, "run_id": run_id, "plan_id": run.get("plan_id")}
            )
        return run

    async def auto_approve(self):
        await automation.auto_approve(self)

    async def decide(
        self, issue_id: str, action: str, message="", model=None, *, plan_id=None, workflow_id=None
    ):
        if action in {"resume", "correct"}:
            item = self.store.get("issues", issue_id)
            if item and item.get("run_id"):
                workflow_id = (self.store.get("runs", item["run_id"]) or {}).get("workflow_id")
        if action in {"approve", "resume", "correct"} and workflow_id is None:
            await self.discover_before_launch(issue_id, model, continues=action in {"resume", "correct"})
        async with self.lock:
            item = self.store.get("issues", issue_id)
            if not item:
                raise FactoryError("issue_not_found", "Unknown issue")
            issue = Issue.model_validate(item["issue"])
            if action == "cancel":
                await self.cancel_issue(item, "operator_canceled")
                return self.store.get("runs", item.get("run_id", "")) or item
            if action in {"ignore", "review"}:
                if item["status"] in {"running", "queued", "retrying"}:
                    raise FactoryError("run_active", "Cancel the execution first")
                if action == "review" and item["status"] != "awaiting_review":
                    raise FactoryError("not_reviewable", "No completed execution is awaiting review")
                if action == "review":
                    run = self.store.get("runs", item["run_id"])
                    if run and worktrees.has_worktree(run):
                        await worktrees.checked_snapshot(self, run)
                if action == "ignore":
                    item["auto_ignored"] = True
                item.update(
                    status="ignored" if action == "ignore" else "reviewed",
                    decision_fingerprint=issue.fingerprint(),
                )
                self.store.put("issues", issue_id, item)
                await self.emit({"event": action, "issue_id": issue_id})
                return item
            if action not in {"approve", "resume", "correct"}:
                raise FactoryError("invalid_action", "Unknown action")
            run = await self._queue_run_locked(
                item, action, message, model, plan_id=plan_id, workflow_id=workflow_id
            )
        self.wake.set()
        return run

    async def create_issue(self, source_id: str, title: str, description="", labels=(), launch=False):
        """Creates a ticket on the source's tracker, observes it at once, and optionally launches it."""
        entry = self.sources.get(source_id)
        if not entry:
            raise FactoryError("source_not_found", "Source configuration is not available")
        adapter = entry["adapter"]
        if not getattr(adapter, "can_create", False):
            raise FactoryError("create_unsupported", "This source cannot create tickets")
        async with self.lock:
            entry["user"] = await adapter.current_user()
            issue = await adapter.create_issue(title, description, list(labels))
            await self.observe(issue, source_id)
            item = self.store.get("issues", issue.id)
        await self.emit({"event": "issue_created", "issue_id": issue.id, "source_id": source_id})
        warning = None if item["eligible"] else self.ineligibility(issue, entry)
        run = None
        matched = entry["source"].matching_auto_approve_label(issue.labels)
        if item["eligible"] and (launch or (item.get("visible") and matched is not None)):
            try:
                if launch:
                    run = await self.decide(issue.id, "approve")
                else:
                    await self.discover_before_launch(issue.id, None)
                    async with self.lock:
                        current_item = self.store.get("issues", issue.id)
                        if current_item:
                            run = await self._queue_run_locked(
                                current_item,
                                "approve",
                                trigger="auto",
                                trigger_label=matched,
                            )
                    self.wake.set()
            except FactoryError as exc:  # The ticket exists: report why it did not start.
                warning = exc.message
        entry["next_poll"] = 0  # The rest of the board is refreshed right away too.
        self.wake.set()
        return {"ticket": self.store.get("issues", issue.id), "run": run, "warning": warning}

    @staticmethod
    def ineligibility(issue: Issue, entry) -> str:
        """Why a freshly created ticket cannot be launched yet."""
        tracker = entry["workflow"].config.tracker
        if issue.assignee_id != (entry.get("user") or {}).get("id"):
            return "The ticket is not assigned to you: the token cannot assign it"
        if not issue.dispatchable:
            return "The ticket is not in an active label or column of the source"
        if issue.state.strip().lower() not in {s.strip().lower() for s in tracker.active_states}:
            return f"The ticket state {issue.state!r} is not an active state of the source"
        return "The ticket does not meet the source's launch conditions"

    async def doctor(self):
        """Runtime checks, plus whether each source's token can create tickets."""
        result = await self.backend.doctor()
        result = await authentication_checks(result, self.settings, self.secrets)
        checks = await write_checks({key: entry["adapter"] for key, entry in self.sources.items()})
        if checks and isinstance(result.get("checks"), list):
            result = {**result, "checks": [*result["checks"], *checks]}
        return result

    async def authentication(self, profile_id):
        return await authentication(
            self.profile_by_id(profile_id), mode=self.execution_mode, secrets=self.secrets
        )

    async def cancel_issue(self, item, reason):
        run_id = item.get("run_id")
        if not run_id:
            return
        if run_id in self.running:
            self.cancel_reasons[run_id] = reason
            self.running[run_id].cancel()
        elif item["status"] in {"queued", "retrying"}:
            run = self.store.get("runs", run_id)
            run.update(status="interrupted", finished_at=now(), error={"code": reason, "message": reason})
            item["status"] = "interrupted"
            self.store.put("runs", run_id, run)
            self.store.put("issues", item["id"], item)

    @property
    def occupied(self):
        return self.running.keys() - self.paused

    @property
    def slots_full(self):
        return len(self.occupied) + len(self.planner.tasks) >= self.settings.max_concurrent_agents

    def has_capacity(self, run):
        if self.slots_full:
            return False
        source_id = run["source_id"]
        agent = self.sources[source_id]["workflow"].config.agent
        same_source = [
            other for key in self.occupied if (other := self.store.get("runs", key))["source_id"] == source_id
        ]

        def state(item):
            return self.store.get("issues", item["issue_id"])["issue"]["state"].lower()

        current_state = state(run)
        limit = agent.max_concurrent_agents_by_state.get(current_state, agent.max_concurrent_agents)
        return (
            len(same_source) < agent.max_concurrent_agents
            and sum(state(other) == current_state for other in same_source) < limit
        )

    async def decide_step(self, run_id, step_id, approval_id, action, comment=""):
        async with self.lock:
            pending = self.approvals.get((run_id, step_id, approval_id))
            if not pending or pending[0].done() or run_id in self.cancel_reasons:
                raise FactoryError("approval_stale", "Cette validation n’est plus active.")
            future, step, unchanged, save = pending
            comment = comment.strip()
            if action not in {"approve", "reject", "cancel"} or (action == "reject" and not comment):
                raise FactoryError("invalid_decision", "Un commentaire est requis pour refuser.")
            if action == "approve" and not await unchanged():
                message = "Le worktree ou un document a changé. Relancez le workflow."
                future.set_exception(FactoryError("approval_stale", message))
                raise FactoryError("approval_stale", message)
            step.decision = {"decision": action, "comment": comment or None, "at": now()}
            step.approval_id = None
            if action == "approve":
                step.status = "waiting_capacity"
            await save(step)
            if action == "cancel":
                run = self.store.get("runs", run_id)
                await self.cancel_issue(self.store.get("issues", run["issue_id"]), "operator_canceled")
            else:
                future.set_result(step.decision)
            return step.decision

    async def dispatch(self):
        queued = [
            r for r in self.store.find("runs", "status", {"queued", "retrying"}) if r["due_at"] <= time.time()
        ]

        def rank(run):
            issue = self.store.get("issues", run["issue_id"])["issue"]
            priority = issue.get("priority")
            return (
                priority if priority in {1, 2, 3, 4} else 5,
                issue.get("created_at") or "9999",
                issue["identifier"],
            )

        for run in sorted(queued, key=rank):
            if self.slots_full:
                break
            entry = self.sources.get(run["source_id"])
            if not entry or entry["error"] or entry["workflow"].error:
                continue
            workflow = entry["workflow"]
            issue_item = self.store.get("issues", run["issue_id"])
            issue = Issue.model_validate(issue_item["issue"])
            if not self.has_capacity(run):
                continue
            if not self.approval_matches(run, issue):
                run["status"], issue_item["status"] = "stale", "stale"
                self.store.put("runs", run["id"], run)
                self.store.put("issues", issue.id, issue_item)
                continue
            # Refresh by ID immediately before acquiring the execution slot.
            try:
                current = await entry["adapter"].fetch_issues_by_ids([issue.id])
                if (
                    not current
                    or not workflow.eligible(current[0])
                    or not self.approval_matches(run, current[0])
                ):
                    run["status"], issue_item["status"] = "stale", "stale"
                    self.store.put("runs", run["id"], run)
                    self.store.put("issues", issue.id, issue_item)
                    continue
            except Exception as exc:
                entry["error"] = safe_error(exc)
                continue
            run.update(status="running", started_at=now(), error=None)
            issue_item["status"] = "running"
            self.store.put("runs", run["id"], run)
            self.store.put("issues", issue.id, issue_item)
            snapshot = {
                "source": entry["source"].model_copy(deep=True),
                "workflow": copy.deepcopy(workflow),
                "profile": self.run_profile(run, entry).model_copy(deep=True),
                "issue": current[0],
                "plan": self.plan_text(run),
                "history": self.history_text(run),
                "definition": self.settings.workflows.get(run.get("workflow_id")),
                "profiles": {
                    p.id: p.model_copy(deep=True)
                    for p in self.settings.profiles
                    if p.id in run.get("images", {})
                },
            }
            self.running[run["id"]] = asyncio.create_task(self.worker(run, snapshot))
            # Start the worker before allowing cancellation: an unstarted coroutine has no finally block.
            await asyncio.sleep(0)

    @contextlib.asynccontextmanager
    async def acp_session(self, backend, name, profile, config, event, servers, model):
        session = self.session_factory(
            backend, name, profile, config, event, mcp_servers=servers, **({"model": model} if model else {})
        )
        try:
            try:
                await session.start()
            finally:
                if getattr(session, "discovered", False):
                    self.remember_models(profile, session.announced)
            yield session
        finally:
            with contextlib.suppress(Exception):
                await session.close()

    async def worker(self, run, snapshot):
        backend, started, workspace = self.backend_for(run), False, None
        name = "df-" + run["id"]
        workflow, source, profile, issue = (snapshot[k] for k in ("workflow", "source", "profile", "issue"))
        profile.image = run.get("resolved_image", profile.image)
        secret_values = []
        outcome, error = "awaiting_review", None

        definition = snapshot.get("definition")
        active = None

        def redact(value):
            if not secret_values:
                return value
            if isinstance(value, str):
                return self.secrets.redact(value, secret_values)
            if isinstance(value, dict):
                return {k: redact(v) for k, v in value.items()}
            if isinstance(value, list):
                return [redact(v) for v in value]
            return value

        def credentials(agent):
            env = {key: self.secrets.resolve(ref) for key, ref in agent.secret_env.items()}
            servers, values = self.mcp_servers(agent, run)
            for secret in [*env.values(), *values]:
                # ACP can quote a credential inside streamed JSON text.
                secret_values.extend(
                    [secret, json.dumps(secret)[1:-1], json.dumps(secret, ensure_ascii=False)[1:-1]]
                )
            return env, servers

        async def event(value):
            value = redact(value)
            if active and "step_id" not in value:
                value["step_id"] = active.step_id
                active.logs.append({"at": now(), **value})
                del active.logs[:-RUN_EVENT_LIMIT]
            self.store.add_run_event(run["id"], value)
            for key in ("agent_info", "resume_capabilities", "session_id"):
                if value.get(key) is not None:
                    if active:
                        setattr(active, key, value[key])
                    else:
                        run[key] = value[key]
            if value.get("usage"):
                run["tokens"] = add_usage(run["tokens"], value["usage"])
                if active:
                    active.tokens = add_usage(active.tokens, value["usage"])
            if active and value.get("event") != "step_status":
                self.store.save_step(run["id"], redact(active.model_dump()))
            self.store.put("runs", run["id"], run)
            await self.emit({"run_id": run["id"], "issue_id": issue.id, **value})

        async def save(step):
            nonlocal active
            if step.status in {"waiting_approval", "waiting_capacity"}:
                run["waiting_step"] = step.step_id
                run["waiting_status"] = step.status
            elif step.status == "running":
                active = step
                run["active_step"] = step.step_id
            elif step is active:
                active = None
                run.pop("active_step", None)
                run.pop("waiting_step", None)
                run.pop("waiting_status", None)
            self.store.save_step(run["id"], redact(step.model_dump()))
            if step.status != "pending":
                await event({"event": "step_status", "step_id": step.step_id, "status": step.status})

        async def start_runtime(agent, env, extra=None):
            nonlocal started
            try:
                options = {}
                if extra is not None:
                    files = skills.distribution(self.settings, agent, extra, run.get("skill_hashes", {}))
                    if files:
                        options["skills"] = files
                await backend.start(name, workspace, agent, env, **options)
                started = True
            except (Exception, asyncio.CancelledError):
                # Podman may have created the named container before start failed.
                with contextlib.suppress(Exception):
                    await backend.stop(name)
                raise

        async def acp(profile_id, prompt, step):
            nonlocal started
            agent = snapshot["profiles"][profile_id]
            agent.image = run["images"][profile_id]
            step.agent_command, step.model = agent.command, agent.default_model
            env, servers = credentials(agent)
            self.store.save_step(run["id"], redact(step.model_dump()))
            # Replace the runtime, keeping only the prepared worktree between profiles.
            await backend.stop(name)
            started = False
            try:
                await start_runtime(agent, env, step.inputs["skills"])
                async with self.acp_session(
                    backend, name, agent, workflow.config.agent, event, servers, step.model
                ) as session:
                    run["turn_count"] += 1
                    return redact(await session.turn(prompt))
            finally:
                if started:
                    await backend.stop(name)
                    started = False
                await start_runtime(profile, {})

        async def snapshot_tree():
            if hasattr(backend, "workspace_path"):
                return await asyncio.to_thread(approval_snapshot, Path(backend.workspace_path(name)))
            return await backend.file_or_terminal(name, {"op": "approval_snapshot"})

        async def approve(step):
            before = await snapshot_tree()

            async def unchanged():
                try:
                    for item in step.artifacts:
                        if item.get("id"):
                            documents.read(self.store, run["id"], item["id"])
                    return await snapshot_tree() == before
                except Exception:
                    return False

            token = digest(
                [
                    run["id"],
                    run["attempt"],
                    step.step_id,
                    step.prompt,
                    step.title,
                    step.artifacts,
                    before,
                    uuid.uuid4().hex,
                ]
            )
            key = (run["id"], step.step_id, token)
            future = asyncio.get_running_loop().create_future()
            try:
                async with self.capacity:
                    self.approvals[key] = (future, step, unchanged, save)
                    self.paused.add(run["id"])
                    step.status, step.approval_id = "waiting_approval", token
                    await save(step)
                    self.capacity.notify_all()
                    self.wake.set()
                decision = await future
                if decision["decision"] == "reject":
                    raise FactoryError("approval_rejected", "Étape refusée par l’opérateur.")
                async with self.capacity:
                    await self.capacity.wait_for(lambda: self.has_capacity(run))
                    self.paused.discard(run["id"])
                if not await unchanged():
                    raise FactoryError(
                        "approval_stale", "Le worktree ou un document a changé pendant l’attente."
                    )
                return decision
            finally:
                self.approvals.pop(key, None)
                step.approval_id = None
                run.pop("waiting_step", None)
                run.pop("waiting_status", None)

        async def collect(spec):
            return await documents.collect(backend, name, self.store.directory, spec, secret_values)

        async def command(argv):
            result = redact(
                await workspace_command(
                    backend, name, workspace.path, argv, workflow.config.validation_timeout_ms
                )
            )
            if active:
                await event({"event": "command_completed", **result})
                if result.get("timed_out"):
                    active.raw_output = result["output"]
                    raise FactoryError("command_timeout", "Workspace command timed out")
            return result

        try:
            async with self.runtime_lock:
                if not self.reaped:
                    await backend.reap()
                    self.reaped = True
            env, mcp_servers = ({}, []) if definition else credentials(profile)
            await event({"event": "preparing_workspace"})
            if run["base_sha"] is None:
                run["base_sha"] = await source_sha(source)
                # Persist the baseline before preparation can create a persistent workspace.
                self.store.put("runs", run["id"], run)
            workspace = await backend.prepare(run["workspace_key"], source, run["base_sha"])
            run["workspace"] = workspace.model_dump()
            await start_runtime(profile, env, None if definition else [])
            if workspace.created_now and workflow.config.hooks.after_create:
                await backend.hook(name, workflow.config.hooks.after_create, workflow.config.hooks.timeout_ms)
            if workflow.config.hooks.before_run:
                await backend.hook(name, workflow.config.hooks.before_run, workflow.config.hooks.timeout_ms)
            if definition:
                ctx = dict(
                    ticket=issue.model_dump(mode="json"),
                    workspace=run["workspace"],
                    results={},
                    steps={},
                    acp=acp,
                    command=command,
                    collect=collect,
                    approve=approve,
                    error=safe_error,
                    validation=workflow.config.validation,
                    validations=run["validations"],
                    plan=snapshot.get("plan"),
                    history=snapshot.get("history"),
                    correction=run["correction"],
                    attempt=run["attempt"] or None,
                )
                await execute_workflow(definition, ctx, save)
                last = next(
                    (v for k, v in reversed(ctx["results"].items()) if ctx["steps"][k] == "completed"), ""
                )
                run["final_message"] = redact(
                    last if isinstance(last, str) else json.dumps(last, ensure_ascii=False)
                )
            else:
                async with self.acp_session(
                    backend, name, profile, workflow.config.agent, event, mcp_servers, run.get("model")
                ) as session:
                    for turn in range(workflow.config.agent.max_turns):
                        run["turn_count"] += 1
                        prompt = (
                            workflow.render(
                                issue,
                                run["attempt"] or None,
                                snapshot.get("plan") or "",
                                prompt=profile.prompt,
                            )
                            if turn == 0
                            else "Continue the approved task, validate your work, and report the handoff status."
                        )
                        if turn == 0 and snapshot.get("history"):
                            prompt += "\n\n" + snapshot["history"]
                        if turn == 0 and run["correction"]:
                            prompt += "\n\nOperator correction:\n" + run["correction"]
                        run["final_message"] = self.secrets.redact(await session.turn(prompt), secret_values)
                        refreshed = await self.sources[source.id]["adapter"].fetch_issues_by_ids([issue.id])
                        if not refreshed or not self.sources[source.id]["workflow"].eligible(refreshed[0]):
                            break
                        if workflow.config.agent.handoff == "local_review":
                            break
                        issue = refreshed[0]
                    else:
                        outcome = "retrying"
            if not run["validations"] or not definition:
                for argv in workflow.config.validation:
                    if argv:
                        result = await command(argv)
                        run["validations"].append(result)
                        await event(
                            {
                                "event": "validation_completed",
                                "command": argv,
                                "exit_code": result["exit_code"],
                            }
                        )
            if workflow.config.agent.handoff == "tracker_state" and outcome != "retrying":
                outcome = "completed"
        except asyncio.CancelledError:
            outcome = "interrupted"
            reason = self.cancel_reasons.pop(run["id"], "operator_canceled")
            error = {"code": reason, "message": reason}
        except Exception as exc:
            error = redact(safe_error(exc))
            outcome = "retrying" if not definition and getattr(exc, "retryable", False) else "failed"
        finally:
            if started:
                if hasattr(backend, "quiesce"):
                    try:
                        await backend.quiesce(name)
                    except Exception:
                        outcome, error = (
                            "failed",
                            {
                                "code": "runtime_quiesce_failed",
                                "message": "Agent descendants could not be stopped before collection",
                            },
                        )
                if workflow.config.hooks.after_run:
                    try:
                        result = await backend.hook(
                            name, workflow.config.hooks.after_run, workflow.config.hooks.timeout_ms
                        )
                        await event({"event": "after_run", "output": result.get("output", "")})
                    except Exception:
                        await event({"event": "hook_failed", "hook": "after_run"})
                try:
                    run["artifacts"] = await backend.collect(
                        name, workspace, self.store.directory / "artifacts" / run["id"]
                    )
                except Exception:
                    await event({"event": "artifact_error"})
                    if outcome in {"awaiting_review", "completed"}:
                        outcome, error = (
                            "failed",
                            {"code": "artifact_error", "message": "Could not export changes"},
                        )
                try:
                    await backend.stop(name)
                except Exception:
                    outcome, error = (
                        "failed",
                        {"code": "runtime_stop_failed", "message": "Run doctor before continuing"},
                    )
            async with self.lock:
                run.update(status=outcome, error=error, finished_at=now())
                if outcome == "retrying":
                    run["attempt"] += 1
                    delay = (
                        1
                        if error is None
                        else min(
                            10 * 2 ** min(run["attempt"] - 1, 16),
                            workflow.config.agent.max_retry_backoff_ms / 1000,
                        )
                    )
                    run["due_at"] = time.time() + delay
                self.store.put("runs", run["id"], run)
                item = self.store.get("issues", run["issue_id"])
                item["status"] = "reviewed" if outcome == "completed" else outcome
                self.store.put("issues", item["id"], item)
                self.running.pop(run["id"], None)
                self.paused.discard(run["id"])
                self.capacity.notify_all()
                await self.emit(
                    {"event": "run_finished", "run_id": run["id"], "status": outcome, "error": error}
                )
            self.wake.set()

    def mcp_servers(self, profile, run=None):
        """The profile's MCP servers with their environment resolved, and the secret values to redact."""
        servers, secret_values = [], []
        for server in profile.mcp_servers:
            if "--ticket-action" in server.args:
                if not run or run.get("trigger") != "auto":
                    continue
                server = server.model_copy(update={"args": [*server.args, "--run-id", run["id"]]})
            secrets = {key: self.secrets.resolve(ref) for key, ref in server.secret_env.items()}
            servers.append((server, {**server.env, **secrets}))
            secret_values += secrets.values()
        return servers, secret_values

    def history_text(self, run) -> str:
        """What the earlier runs of a correction/resume chain did, oldest first, for the agent's prompt.

        A correction starts a new agent session in the same workspace: without this the agent would
        not know its own report, the earlier corrections or why the validations failed.
        """
        chain, seen, run_id = [], set(), run.get("previous_run_id")
        while run_id and run_id not in seen and len(chain) < HISTORY_RUNS:
            seen.add(run_id)
            previous = self.store.get("runs", run_id)
            if not previous:
                break
            chain.append(previous)
            run_id = previous.get("previous_run_id")
        if not chain:
            return ""
        sections, budget = [], HISTORY_LIMIT
        # The most recent runs matter most: they are written first and kept when the budget runs out.
        for number, previous in zip(range(len(chain), 0, -1), chain, strict=True):
            section = history_section(number, previous)
            if len(section) > budget:
                break
            sections.insert(0, section)
            budget -= len(section)
        return (
            "Previous work on this task (you are continuing it):\n\n"
            "The workspace already contains the changes made by the earlier runs below. Build on them "
            "instead of starting over.\n\n" + "\n\n".join(sections)
        )

    def plan_text(self, run):
        """The validated plan a run implements; approval_matches has checked it is the approved one."""
        plan = self.store.get("plans", run["plan_id"]) if run.get("plan_id") else None
        return (validated_content(plan) or "") if plan else ""

    async def cleanup_terminal(self, run):
        try:
            if any(
                self.store.get("runs", run_id)["workspace_key"] == run["workspace_key"]
                for run_id in self.running
            ):
                return
            backend = self.backend_for(run)
            entry = self.sources[run["source_id"]]
            hook = entry["workflow"].config.hooks.before_remove
            if hook or run.get("execution_mode") == "local":
                name = "df-" + uuid.uuid4().hex
                workspace = Workspace.model_validate(run["workspace"])
                await backend.start(name, workspace, self.run_profile(run, entry), {})
                try:
                    if hook:
                        try:
                            await backend.hook(name, hook, entry["workflow"].config.hooks.timeout_ms)
                        except Exception:
                            await self.emit({"event": "hook_failed", "hook": "before_remove"})
                    if hasattr(backend, "quiesce"):
                        await backend.quiesce(name)
                    if run.get("execution_mode") == "local":
                        run["artifacts"] = await backend.collect(
                            name, workspace, self.store.directory / "artifacts" / run["id"]
                        )
                        self.store.put("runs", run["id"], run)
                finally:
                    await backend.stop(name)
            await backend.cleanup(run["workspace_key"])
            for related in self.store.find("runs", "workspace_key", [run["workspace_key"]]):
                if related["workspace_key"] == run["workspace_key"]:
                    related["workspace"] = None
                    related["workspace_removed"] = True
                    self.store.put("runs", related["id"], related)
        except Exception:
            await self.emit({"event": "cleanup_failed", "run_id": run["id"]})

    def automation_error(self, entry):
        try:
            automation.validate_rules(
                entry["source"],
                entry["workflow"].config.tracker,
                self.settings.profiles,
                entry["adapter"],
                self.settings.workflows,
            )
        except FactoryError as exc:
            return exc.public()
        return None

    def state(self):
        retrying = self.store.find("runs", "status", ["retrying"])
        repositories = {source.id: source.repository or None for source in self.settings.sources}
        colors = {source.id: source.color for source in self.settings.sources}
        auto_approve_labels = {
            source.id: list(source.auto_approve_labels) for source in self.settings.sources
        }
        return {
            "generated_at": now(),
            "workflows": list(self.settings.workflows),
            "demo": self.demo,
            "execution_mode": self.execution_mode,
            "counts": {
                "running": len(self.occupied),
                "waiting": len(self.paused),
                "retrying": len(retrying),
                "planning": len(self.planner.tasks),
            },
            "running": self.store.find("runs", "id", self.running),
            "retrying": retrying,
            "agent_totals": self.store.token_totals(),
            "rate_limits": None,
            "last_error": self.last_error,
            "sources": [
                {
                    "id": key,
                    "repository": repositories.get(key),
                    "color": colors.get(key),
                    "user": entry["user"],
                    "error": entry["error"] or entry["workflow"].error,
                    "can_create": bool(getattr(entry["adapter"], "can_create", False)),
                    "auto_approve_labels": list(entry["source"].auto_approve_labels),
                    "auto_launch_rules": [r.model_dump() for r in entry["source"].launch_rules],
                    "forbidden_auto_launch_tags": sorted(
                        automation.forbidden_tags(entry["workflow"].config.tracker, entry["adapter"])
                    ),
                    "automation_error": self.automation_error(entry),
                    **source_summary(entry["workflow"]),
                }
                for key, entry in self.sources.items()
            ]
            + [
                {
                    "id": key,
                    "repository": repositories.get(key),
                    "color": colors.get(key),
                    "user": None,
                    "error": error,
                    "kind": None,
                    "remote": None,
                    "secret": None,
                    "auto_approve_labels": auto_approve_labels.get(key, []),
                }
                for key, error in self.source_errors.items()
            ],
        }


def add_usage(totals, usage):
    totals = totals or {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    return {key: count + usage.get(key, 0) for key, count in totals.items()}


async def workspace_command(backend, name, cwd, argv, timeout_ms):
    terminal = await backend.file_or_terminal(
        name,
        {
            "op": "terminal_create",
            "command": argv[0],
            "args": argv[1:],
            "cwd": cwd,
        },
    )
    try:
        deadline = time.monotonic() + timeout_ms / 1000
        while True:
            result = await backend.file_or_terminal(
                name,
                {
                    "op": "terminal_output",
                    "terminal_id": terminal["terminal_id"],
                    "output_byte_limit": 65536,
                },
            )
            summary = {"command": argv, "output": result["output"], "truncated": result["truncated"]}
            if result.get("exit_status"):
                return {**summary, "exit_code": result["exit_status"]["exit_code"]}
            if time.monotonic() >= deadline:
                await backend.file_or_terminal(name, {"op": "terminal_kill", **terminal})
                return {**summary, "exit_code": 137, "timed_out": True}
            await asyncio.sleep(0.25)
    finally:
        await backend.file_or_terminal(name, {"op": "terminal_release", **terminal})


def launch_target(run, source):
    return (
        "workflow:" + run["workflow_id"] if run.get("workflow_id") else run.get("profile_id", source.profile)
    )


def definition_hash(settings, workflow_id):
    definition = settings.workflows.get(workflow_id)
    if not definition:
        raise FactoryError("workflow_not_found", f"Unknown workflow: {workflow_id}")
    ids = {node.profile for node in definition.steps.values()}
    # Preserve pre-V1 approvals when no new options are selected.
    steps = definition.model_dump()["steps"]
    for fields in steps.values():
        for key in ("skills", "artifacts", "artifacts_from", "title"):
            if not fields[key]:
                del fields[key]
    # Insertion order also determines the order of independent steps.
    return digest(
        [
            list(steps.items()),
            {p.id: profile_hash(p) for p in settings.profiles if p.id in ids},
        ]
    )


def routing_hash(source):
    """Fingerprint of a source's routing in an approval.

    An empty auto_approve_labels list is left out so approvals given before auto-approval
    existed stay valid. Display color never affects routing.
    """
    excluded = {"color"}
    if not source.auto_approve_labels:
        excluded.add("auto_approve_labels")
    if not source.auto_launch_rules:
        excluded.add("auto_launch_rules")
    return digest(source.model_dump(exclude=excluded))


def profile_hash(profile):
    """Fingerprint of the profile in an approval: a change to the agent's setup invalidates it.

    Omit empty optional settings to preserve earlier approvals.
    """
    excluded = set()
    if not profile.skills:
        excluded.add("skills")
    if not profile.mcp_servers:
        excluded.add("mcp_servers")
    if profile.prompt is None:
        excluded.add("prompt")
    return digest(profile.model_dump(exclude=excluded))


def approval_profile_hash(profile, model=None):
    # Runs without a model keep the hash they were approved with.
    base = profile_hash(profile)
    return base if not model else digest([base, model])


def source_summary(workflow):
    """What a source points at, for display."""
    tracker = workflow.config.tracker
    provider = tracker.provider
    if tracker.kind == "github":
        remote = provider.get("repository")
    elif tracker.kind == "azure_devops":
        remote = "/".join(str(provider[k]) for k in ("project", "team") if provider.get(k))
    elif tracker.kind == "m365_excel":
        remote = " · ".join(str(provider[k]) for k in ("file", "table") if provider.get(k))
    elif tracker.kind == "m365_list":
        remote = provider.get("list")
    elif tracker.kind == "excel_file":
        remote = " · ".join(
            x for x in (Path(str(provider.get("path", ""))).name, str(provider.get("table") or "")) if x
        )
    else:
        remote = provider.get("project")
    ref = str(provider.get("token_ref", ""))
    # The reference names a vault entry or an environment variable, never the token itself.
    return {"kind": tracker.kind, "remote": str(remote) if remote else None, "secret": ref or None}


# JSON-RPC errors an ACP agent may answer with. Only the standard code is reported: the agent's
# own message and data may carry prompts, paths or credentials.
HISTORY_RUNS = 10
HISTORY_LIMIT = 60_000
HISTORY_FIELD_LIMIT = 8_000


def clip(text: str, limit: int) -> str:
    """The end of a long text: a report or a test output concludes at its end."""
    text = (text or "").strip()
    return text if len(text) <= limit else "[...]\n" + text[-limit:]


def history_section(number: int, run) -> str:
    lines = [f"### Run {number} ({run.get('status', 'unknown')})"]
    if run.get("correction"):
        lines.append("Operator correction:\n" + clip(run["correction"], HISTORY_FIELD_LIMIT))
    if run.get("error"):
        lines.append(f"Error: {run['error'].get('message', run['error'].get('code', ''))}")
    if run.get("final_message"):
        lines.append("Your final report:\n" + clip(run["final_message"], HISTORY_FIELD_LIMIT))
    files = (run.get("artifacts") or {}).get("files")
    if files:
        lines.append("Files changed since the base commit:\n" + clip(files, HISTORY_FIELD_LIMIT // 2))
    for validation in run.get("validations") or []:
        command = " ".join(validation.get("command") or [])
        line = f"Validation `{command}` exited with {validation.get('exit_code')}"
        if validation.get("exit_code") != 0 and validation.get("output"):
            line += ":\n" + clip(validation["output"], HISTORY_FIELD_LIMIT // 4)
        lines.append(line)
    return "\n\n".join(lines)


ACP_ERRORS = {
    -32000: (
        "agent_auth_required",
        "The agent is not signed in: log in with its own CLI (for example `claude` then /login), "
        "or attach an API key to the agent profile",
    ),
    -32002: ("agent_resource_not_found", "The agent could not find a requested resource"),
    -32601: ("agent_method_not_found", "The agent does not support a required ACP method"),
    -32602: ("agent_invalid_params", "The agent rejected the request parameters"),
    -32603: ("agent_internal_error", "The agent reported an internal error"),
    -32800: ("agent_request_cancelled", "The agent request was cancelled"),
}


def safe_error(exc):
    if isinstance(exc, FactoryError):
        return exc.public()
    if isinstance(exc, RequestError):
        code, message = ACP_ERRORS.get(
            exc.code, ("agent_request_error", f"The agent returned an error (ACP code {exc.code})")
        )
        return {"code": code, "message": message, "retryable": False}
    # Upstream exceptions may contain credentials, prompts, URLs or filesystem contents.
    return {
        "code": "operation_failed",
        "message": f"Operation failed ({type(exc).__name__})",
        "retryable": False,
    }
