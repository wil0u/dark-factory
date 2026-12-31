"""Automatic launch policy and durable, independently retried trigger cleanup."""

from __future__ import annotations

import time

from .config import normalize
from .domain import FactoryError, Issue, digest

TERMINAL = {"awaiting_review", "completed", "failed", "interrupted", "stale"}


def forbidden_tags(tracker, adapter=None) -> set[str]:
    tags = normalize(tracker.required_labels)
    if tracker.kind == "demo":
        tags.add("demo")
    if tracker.kind == "github":
        tags |= normalize(tracker.provider.get("active_labels", []))
    if tracker.kind == "gitlab":
        tags |= normalize(tracker.provider.get("active_columns", []))
        board = getattr(adapter, "_scope", None) or {}
        tags |= normalize([x["name"] if isinstance(x, dict) else x for x in board.get("labels", [])])
    return tags


def validate_rules(source, tracker, profiles, adapter=None, workflows=()):
    conflicts = {rule.tag for rule in source.launch_rules} & forbidden_tags(tracker, adapter)
    if conflicts:
        raise FactoryError(
            "auto_launch_unsafe_tag",
            "Automatisation suspendue : tags ajoutés automatiquement "
            "ou nécessaires à l’éligibilité : " + ", ".join(sorted(conflicts)),
        )
    targets = {profile.id for profile in profiles} | {"workflow:" + key for key in workflows}
    for rule in source.launch_rules:
        if (rule.profile or source.launch_target) not in targets:
            raise FactoryError(
                "profile_not_found", f"Cible indisponible : {rule.profile or source.launch_target}"
            )


def check_migration(engine, issue, target):
    if not engine.plan_history.list(issue.id):
        return
    flow = (
        engine.settings.workflows.get(target.removeprefix("workflow:"))
        if target.startswith("workflow:")
        else None
    )
    if flow and all(s.type == "approval" and not s.when for s in flow.steps.values() if not s.depends_on):
        return
    raise FactoryError(
        "auto_launch_migration",
        "Ancien plan lié. Migrez la règle vers un workflow commençant par une validation ou lancez manuellement.",
    )


def failure(previous, key, exc):
    attempts = (previous or {}).get("attempts", 0) + 1 if (previous or {}).get("key") == key else 1
    retryable = getattr(exc, "retryable", False)
    delay = max(min(10 * 2 ** min(attempts - 1, 16), 300), getattr(exc, "retry_after", 0))
    return {
        "key": key,
        "attempts": attempts,
        "error": exc.public()
        if isinstance(exc, FactoryError)
        else {
            "code": "operation_failed",
            "message": f"Operation failed ({type(exc).__name__})",
            "retryable": False,
        },
        "next_retry_at": time.time() + delay if retryable else None,
    }


async def auto_approve(engine):
    for item in engine.store.all("issues"):
        entry = engine.sources.get(item.get("source_id"))
        if not entry or entry["error"] or entry["workflow"].error:
            continue
        source, workflow = entry["source"], entry["workflow"]
        if not source.launch_rules:
            if item.pop("auto_launch_status", None):
                engine.store.put("issues", item["id"], item)
            continue
        if not item.get("eligible") or not item.get("visible"):
            continue
        if item.get("auto_ignored") or item["status"] in {"ignored", "queued", "running", "retrying"}:
            continue
        previous_run = engine.store.get("runs", item.get("run_id") or "")
        if previous_run and previous_run.get("trigger") != "auto" and not previous_run.get("auto_origin"):
            continue  # Preserve manual decisions, including cancellation and review.
        issue = Issue.model_validate(item["issue"])
        if not source.matching_auto_approve_label(issue.labels):
            if item.pop("auto_launch_status", None):
                engine.store.put("issues", item["id"], item)
            continue
        if engine.store.consumed_tags(source.id, issue.id) & set(issue.labels):
            continue
        key = digest(
            [
                issue.fingerprint(),
                workflow.hash,
                engine.settings.workflows_yaml,
                source.fingerprint_data(),
                [p.model_dump() for p in engine.settings.profiles],
                bool(engine.plan_history.list(issue.id)),
            ]
        )
        prior = item.get("auto_launch_status")
        if (
            prior
            and prior["key"] == key
            and (prior["next_retry_at"] is None or prior["next_retry_at"] > time.time())
        ):
            continue
        try:
            validate_rules(
                source,
                workflow.config.tracker,
                engine.settings.profiles,
                entry["adapter"],
                engine.settings.workflows,
            )
            profile_id, tags = source.resolve_launch(issue.labels)
            await engine._queue_run_locked(
                item, "approve", trigger="auto", trigger_label=tags[0], profile_id=profile_id
            )
        except Exception as exc:
            status = failure(prior, key, exc)
            item["auto_launch_status"] = status
            engine.store.put("issues", item["id"], item)
            if not prior or prior["error"] != status["error"]:
                await engine.emit(
                    {"event": "auto_approve_failed", "issue_id": issue.id, "source_id": source.id, **status}
                )


async def cleanup_tags(engine):
    for run in engine.store.find("runs", "status", TERMINAL):
        if run.get("trigger") != "auto" or not run.get("started_at"):
            continue
        cleanup = run.get("tag_cleanup") or {}
        if cleanup.get("status") == "removed" or cleanup.get("next_retry_at", 0) > time.time():
            continue
        # A confirmed manual removal can rearm a tag before a delayed cleanup. Never let
        # an old run remove a tag now owned by a newer execution.
        tags = sorted(engine.store.claimed_tags(run["id"]))
        if not tags:
            run["tag_cleanup"] = {"status": "removed"}
            engine.store.complete_tag_cleanup(run)
            event = {"event": "auto_launch_tags_removed", "tags": run.get("trigger_labels", [])}
            engine.store.add_run_event(run["id"], event)
            await engine.emit({"run_id": run["id"], **event})
            continue
        entry = engine.sources.get(run["source_id"])
        if not entry or entry["error"] or entry["workflow"].error:
            continue
        adapter = entry["adapter"]
        try:
            current = await adapter.fetch_issues_by_ids([run["issue_id"]])
            if not current:
                raise FactoryError(
                    "tag_cleanup_unavailable", "Ticket introuvable pour le retrait des tags.", retryable=True
                )
            if set(tags) & set(current[0].labels):
                if not hasattr(adapter, "remove_labels"):
                    raise FactoryError(
                        "tag_cleanup_unsupported", "Ce tracker ne permet pas le retrait des tags."
                    )
                await adapter.remove_labels(current[0], tags)
            # Confirm remotely before rearming. Never trust a write acknowledgement alone.
            refreshed = await adapter.fetch_issues_by_ids([run["issue_id"]])
            if not refreshed or set(tags) & set(refreshed[0].labels):
                raise FactoryError(
                    "tag_cleanup_unconfirmed", "Retrait des tags non confirmé.", retryable=True
                )
            run["tag_cleanup"] = {"status": "removed"}
            engine.store.complete_tag_cleanup(run)
            await engine.observe(refreshed[0], run["source_id"])
            event = {"event": "auto_launch_tags_removed", "tags": tags}
            engine.store.add_run_event(run["id"], event)
            await engine.emit({"run_id": run["id"], **event})
        except Exception as exc:
            status = failure(cleanup, run["id"], exc)
            # Permission errors are retried slowly: fixing a token requires no rerun of the task.
            status["next_retry_at"] = status["next_retry_at"] or time.time() + 300
            run["tag_cleanup"] = {"status": "pending", **status}
            engine.store.put("runs", run["id"], run)
            if cleanup.get("error") != status["error"]:
                event = {"event": "auto_launch_tag_cleanup_failed", **status}
                engine.store.add_run_event(run["id"], event)
                await engine.emit({"run_id": run["id"], **event})
