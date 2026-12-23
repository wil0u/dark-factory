"""Plans: an agent analyses a ticket without changing the code; the operator edits and validates
the plan, then launches the implementation with it.

A plan keeps every version. Generating or revising one runs the agent once, read-only, in a
disposable worktree that is removed afterwards, whatever the outcome.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import uuid

from .domain import FactoryError, Issue, digest, now, workspace_key
from .execution import source_sha

PLAN_LIMIT = 200_000
COMMENT_LIMIT = 20_000

PLAN_INSTRUCTIONS = """You are preparing an implementation plan, not implementing it.

Analyse the task below and the repository, but do not modify, create or delete any file: this
session is read-only and its workspace is discarded afterwards. Do not change tickets or other
external resources.

Answer with the plan only, in Markdown: the approach, the files to change and why, the steps in
order, the tests to add or run, and the risks or open questions."""


def latest(plan) -> dict | None:
    return plan["versions"][-1] if plan["versions"] else None


def validated_content(plan) -> str | None:
    """The text of the validated version, or None if the plan is not validated."""
    if plan["status"] != "validated":
        return None
    version = next((v for v in plan["versions"] if v["number"] == plan["validated_version"]), None)
    return version["content"] if version else None


def plan_prompt(workflow, issue: Issue, previous: str, comment: str, *, prompt: str | None = None) -> str:
    parts = [PLAN_INSTRUCTIONS, "Task:\n\n" + workflow.render(issue, None, prompt=prompt)]
    if previous:
        parts.append("Current plan:\n\n" + previous)
    if comment:
        parts.append(
            "Operator comments on the current plan:\n\n"
            + comment
            + "\n\nRevise the plan accordingly and answer with the complete revised plan."
        )
    return "\n\n".join(parts)


def publication(version, validated: bool) -> str:
    """The comment that publishes a plan version on its ticket."""
    state = "validée" if validated else "brouillon, pas encore validée"
    return (
        "## Plan d'implémentation\n\n"
        + version["content"]
        + f"\n\n---\n_Version {version['number']} ({state}), publiée depuis Dark Factory._"
    )


class Planner:
    """Plan generation and decisions. Shares the orchestrator's lock, store and agent slots."""

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        self.store = orchestrator.store
        self.tasks: dict[str, asyncio.Task] = {}

    def get(self, plan_id: str) -> dict:
        plan = self.store.get("plans", plan_id)
        if not plan:
            raise FactoryError("plan_not_found", "Unknown plan")
        return plan

    def with_events(self, plan_id: str) -> dict:
        """A plan as the API serves it, with the activity of its generations under `events`."""
        plan = self.get(plan_id)
        plan["events"] = self.store.run_events(plan_id)
        return plan

    def list(self, issue_id: str | None = None) -> list[dict]:
        if issue_id:
            return self.store.find("plans", "issue_id", [issue_id])
        return self.store.all("plans")

    async def changed(self, plan):
        plan["updated_at"] = now()
        self.store.put("plans", plan["id"], plan)
        await self.orchestrator.emit(
            {
                "event": "plan_updated",
                "plan_id": plan["id"],
                "issue_id": plan["issue_id"],
                "status": plan["status"],
            }
        )

    def recover(self):
        """Generations cut short by a restart: the plan keeps its last version, if any."""
        for plan in self.store.find("plans", "status", ["generating"]):
            plan.update(
                status="draft" if plan["versions"] else "failed",
                generation=None,
                error={"code": "host_restarted", "message": "Generation was interrupted. Start it again."},
                updated_at=now(),
            )
            self.store.put("plans", plan["id"], plan)

    async def close(self):
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*list(self.tasks.values()), return_exceptions=True)

    async def observe(self, issue: Issue):
        """Called with the orchestration lock held: a changed request makes its plans obsolete."""
        for plan in self.store.find("plans", "issue_id", [issue.id]):
            if (
                plan["status"] in {"draft", "validated"}
                and plan["issue_fingerprint"] != issue.plan_fingerprint()
            ):
                plan["status"] = "obsolete"
                await self.changed(plan)

    def matches(self, run) -> bool:
        """A run made with a plan stays valid while that exact plan is validated."""
        if not run.get("plan_id"):
            return True
        plan = self.store.get("plans", run["plan_id"])
        content = validated_content(plan) if plan else None
        return (
            content is not None
            and digest(content) == run.get("plan_hash")
            and plan["validated_version"] == run.get("plan_version")
        )

    def approved(self, plan_id: str, issue_id: str) -> tuple[dict, str]:
        plan = self.get(plan_id)
        if plan["issue_id"] != issue_id:
            raise FactoryError("plan_mismatch", "This plan belongs to another ticket")
        content = validated_content(plan)
        if content is None:
            raise FactoryError("plan_not_validated", "Validate the plan before implementing it")
        return plan, content

    # Operator actions: each takes the orchestration lock.

    async def generate(self, issue_id: str, model: str | None = None) -> dict:
        """A new plan for a ticket, written by `model` or the profile's default one."""
        await self.orchestrator.discover_before_launch(issue_id, model)
        async with self.orchestrator.lock:
            item = self.store.get("issues", issue_id)
            if not item:
                raise FactoryError("issue_not_found", "Unknown issue")
            snapshot = await self.snapshot(item)
            snapshot["model"] = self.choose_model(snapshot["profile"], model)
            issue = snapshot["issue"]
            plan = {
                "id": uuid.uuid4().hex,
                "issue_id": issue.id,
                "source_id": item["source_id"],
                "identifier": issue.identifier,
                "title": issue.title,
                "status": "generating",
                "model": None,
                "versions": [],
                "validated_version": None,
                "validated_at": None,
                "issue_fingerprint": issue.plan_fingerprint(),
                "generation": None,
                "error": None,
                "published": None,
                "created_at": now(),
                "updated_at": now(),
            }
            await self.start(plan, snapshot, comment="")
            return plan

    async def revise(self, plan_id: str, comment: str, model: str | None = None) -> dict:
        """A new version written by the agent from the operator's comments.

        Without a model, the agent keeps the one that wrote the plan.
        """
        comment = comment.strip()[:COMMENT_LIMIT]
        if not comment:
            raise FactoryError("comment_required", "Say what the agent should change")
        await self.orchestrator.discover_before_launch(self.get(plan_id)["issue_id"], model)
        async with self.orchestrator.lock:
            plan = self.get(plan_id)
            if plan["status"] == "generating":
                raise FactoryError("plan_busy", "The agent is already working on this plan")
            if not plan["versions"]:
                raise FactoryError("plan_empty", "Generate the plan again instead")
            item = self.store.get("issues", plan["issue_id"])
            if not item:
                raise FactoryError("issue_not_found", "Unknown issue")
            snapshot = await self.snapshot(item)
            snapshot["model"] = self.choose_model(snapshot["profile"], model, plan.get("model"))
            await self.start(plan, snapshot, comment=comment)
            return plan

    async def edit(self, plan_id: str, content: str) -> dict:
        """A new version written by hand. It is a draft until validated again."""
        content = content.strip()
        if not content or len(content) > PLAN_LIMIT:
            raise FactoryError("invalid_plan", f"A plan holds 1 to {PLAN_LIMIT} characters")
        async with self.orchestrator.lock:
            plan = self.get(plan_id)
            if plan["status"] == "generating":
                raise FactoryError("plan_busy", "The agent is already working on this plan")
            if latest(plan) and latest(plan)["content"] == content:
                return plan
            item = self.store.get("issues", plan["issue_id"])
            self.add_version(plan, content, author="operator", comment="", issue=item and item["issue"])
            await self.changed(plan)
            return plan

    async def validate(self, plan_id: str) -> dict:
        async with self.orchestrator.lock:
            plan = self.get(plan_id)
            if plan["status"] != "draft" or not plan["versions"]:
                raise FactoryError("plan_not_draft", "Only a draft plan can be validated")
            plan.update(
                status="validated", validated_version=latest(plan)["number"], validated_at=now(), error=None
            )
            await self.changed(plan)
            return plan

    async def cancel(self, plan_id: str) -> dict:
        async with self.orchestrator.lock:
            self.get(plan_id)
            task = self.tasks.get(plan_id)
        if task:
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
        return self.get(plan_id)

    async def publish(self, plan_id: str) -> dict:
        """Posts the plan as a comment on its ticket: the validated version, otherwise the latest."""
        async with self.orchestrator.lock:
            plan = self.get(plan_id)
            if plan["status"] == "generating":
                raise FactoryError("plan_busy", "The agent is already working on this plan")
            validated = plan["status"] == "validated"
            number = plan["validated_version"] if validated else None
            version = next((v for v in plan["versions"] if v["number"] == number), latest(plan))
            if not version:
                raise FactoryError("plan_empty", "There is no plan to publish yet")
            item = self.store.get("issues", plan["issue_id"])
            entry = self.orchestrator.sources.get(plan["source_id"])
            if not item or not entry:
                raise FactoryError("source_unavailable", "Source configuration is not available")
            adapter = entry["adapter"]
            if not getattr(adapter, "comment_issue", None):
                raise FactoryError("comment_unsupported", "This source cannot comment on tickets")
            issue = Issue.model_validate(item["issue"])
        # The tracker call runs outside the lock: it can take a while and changes nothing here.
        posted = await adapter.comment_issue(issue, publication(version, validated))
        async with self.orchestrator.lock:
            plan = self.get(plan_id)
            plan["published"] = {
                "version": version["number"],
                "validated": validated,
                "url": (posted or {}).get("url") or issue.url,
                "published_at": now(),
            }
            await self.changed(plan)
            return plan

    # Generation.

    def choose_model(self, profile, model, previous=None):
        """The model a generation asks for, checked the way a launch checks it; None: the agent's."""
        model = (model or "").strip() or previous or profile.default_model
        if model:
            self.orchestrator.check_model(profile, model)
        return model or None

    async def snapshot(self, item) -> dict:
        """Current ticket and configuration, checked the way a launch checks them."""
        orchestrator = self.orchestrator
        entry = orchestrator.sources.get(item["source_id"])
        if not entry:
            raise FactoryError("source_unavailable", "Source configuration is not available")
        entry["workflow"].reload()
        if entry["workflow"].error:
            raise FactoryError("workflow_invalid", "Fix the workflow before planning")
        current = await entry["adapter"].fetch_issues_by_ids([item["id"]])
        if not current:
            raise FactoryError("issue_ineligible", "Issue is no longer visible")
        return {
            "source": entry["source"].model_copy(deep=True),
            "workflow": copy.deepcopy(entry["workflow"]),
            "profile": orchestrator.profile(entry["source"]).model_copy(deep=True),
            "issue": current[0],
        }

    async def start(self, plan, snapshot, *, comment):
        """Called with the lock held. Planning uses an agent slot, like a run."""
        orchestrator = self.orchestrator
        if len(orchestrator.running) + len(self.tasks) >= orchestrator.settings.max_concurrent_agents:
            raise FactoryError("agents_busy", "Every agent slot is in use: wait for a run to finish")
        model = snapshot.get("model")
        plan.update(
            status="generating",
            model=model,
            error=None,
            generation={"comment": comment, "model": model, "started_at": now()},
        )
        await self.changed(plan)
        self.tasks[plan["id"]] = asyncio.create_task(self.work(plan["id"], snapshot, comment))
        # Start the task before allowing cancellation: an unstarted coroutine has no finally block.
        await asyncio.sleep(0)

    def add_version(self, plan, content, *, author, comment, issue, model=None):
        number = (latest(plan) or {"number": 0})["number"] + 1
        plan["versions"].append(
            {
                "number": number,
                "content": content,
                "author": author,
                "comment": comment,
                "model": model,
                "created_at": now(),
            }
        )
        plan["status"] = "draft"
        plan["error"] = None
        if issue:
            plan["issue_fingerprint"] = Issue.model_validate(issue).plan_fingerprint()

    async def work(self, plan_id, snapshot, comment):
        orchestrator = self.orchestrator
        backend = orchestrator.backend
        workflow, source, profile, issue = (snapshot[k] for k in ("workflow", "source", "profile", "issue"))
        model = snapshot.get("model")
        previous = latest(self.get(plan_id))
        name = "df-plan-" + uuid.uuid4().hex
        key = workspace_key(f"plan-{plan_id}-{uuid.uuid4().hex[:8]}")
        session, prepared, started, secret_values = None, False, False, []
        content, error = "", None

        async def event(value):
            if secret_values:
                value = json.loads(orchestrator.secrets.redact(json.dumps(value), secret_values))
            # Plan ids are UUIDs like run ids: the plan's activity shares the run activity table.
            self.store.add_run_event(plan_id, value)
            await orchestrator.emit({"plan_id": plan_id, "issue_id": issue.id, **value})

        await event({"event": "generation_started", "revision": bool(comment), "model": model})
        try:
            async with orchestrator.runtime_lock:
                if not orchestrator.reaped:
                    await backend.reap()
                    orchestrator.reaped = True
            if hasattr(backend, "resolve_image"):
                profile.image = await backend.resolve_image(profile.image)
            env = {k: orchestrator.secrets.resolve(ref) for k, ref in profile.secret_env.items()}
            # The profile's MCP servers help the analysis; the read-only client still refuses their
            # calls that ask for a permission other than reading.
            mcp_servers, mcp_secrets = orchestrator.mcp_servers(profile)
            secret_values = list(env.values()) + mcp_secrets
            await event({"event": "preparing_workspace"})
            workspace = await backend.prepare(key, source, await source_sha(source))
            prepared = True
            await backend.start(name, workspace, profile, env)
            started = True
            session = orchestrator.session_factory(
                backend,
                name,
                profile,
                workflow.config.agent,
                event,
                mcp_servers,
                read_only=True,
                **({"model": model} if model else {}),
            )
            try:
                await session.start()
            finally:
                # Even a refused model teaches which models the agent offers.
                if getattr(session, "discovered", False):
                    orchestrator.remember_models(profile, session.announced)
            text = await session.turn(
                plan_prompt(
                    workflow, issue, previous["content"] if previous else "", comment, prompt=profile.prompt
                )
            )
            # An agent in its own plan mode may hand the plan over as a request to leave that mode.
            content = text.strip() or (getattr(session, "proposed_plan", "") or "").strip()
            content = orchestrator.secrets.redact(content, secret_values)[:PLAN_LIMIT]
            if not content:
                raise FactoryError("plan_empty", "The agent answered without a plan")
        except asyncio.CancelledError:
            error = {"code": "operator_canceled", "message": "Generation canceled"}
        except Exception as exc:
            from .orchestrator import safe_error

            error = safe_error(exc)
        finally:
            if session:
                with contextlib.suppress(Exception):
                    await session.close()
            if started:
                with contextlib.suppress(Exception):
                    if hasattr(backend, "quiesce"):
                        await backend.quiesce(name)
                    await backend.stop(name)
            if prepared:
                try:
                    await getattr(backend, "discard", backend.cleanup)(key)
                except Exception:
                    await event({"event": "cleanup_failed", "workspace_key": key})
            async with orchestrator.lock:
                plan = self.get(plan_id)
                if error:
                    plan["status"] = "draft" if plan["versions"] else "failed"
                    plan["error"] = error
                else:
                    self.add_version(
                        plan,
                        content,
                        author="agent",
                        comment=comment,
                        issue=issue.model_dump(mode="json"),
                        model=model,
                    )
                    # The ticket may have changed while the agent worked: compare with the current one.
                    item = self.store.get("issues", plan["issue_id"])
                    if (
                        item
                        and Issue.model_validate(item["issue"]).plan_fingerprint()
                        != plan["issue_fingerprint"]
                    ):
                        plan["status"] = "obsolete"
                plan["generation"] = None
                self.tasks.pop(plan_id, None)
                await event(
                    {"event": "generation_finished", "status": plan["status"], "error": plan["error"]}
                )
                await self.changed(plan)
            orchestrator.wake.set()
