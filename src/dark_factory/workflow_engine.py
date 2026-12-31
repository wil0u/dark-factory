"""Sequential workflow execution. Only the registered functions receive the Python context."""

from __future__ import annotations

import asyncio
import json
import time

from pydantic import ValidationError

from .config import prompt_environment, render_prompt
from .domain import FactoryError
from .workflow_models import StepRun, output_schema


def evaluate_when(condition, ctx):
    if condition is None:
        return True
    value = ctx
    for key in condition.split("."):
        if not isinstance(value, dict) or key not in value:
            raise FactoryError("condition_missing", f"Missing reference: {condition}")
        value = value[key]
    if not isinstance(value, bool):
        raise FactoryError("condition_invalid", f"Boolean expected: {condition}")
    return value


async def run_tests(ctx):
    if not any(ctx["validation"]):
        raise FactoryError(
            "validation_missing",
            "run_tests nécessite des commandes dans la section validation du fichier de configuration de la source (source_config).",
        )
    checks = [await ctx["command"](argv) for argv in ctx["validation"] if argv]
    ctx["validations"].extend(checks)
    return {"passed": all(c["exit_code"] == 0 for c in checks), "checks": checks}


async def get_git_diff(ctx):
    result = await ctx["command"](["git", "diff", "--no-ext-diff", ctx["workspace"]["base_sha"], "--"])
    if result["exit_code"]:
        raise FactoryError("git_diff_failed", "git diff failed")
    return result


FUNCTIONS = {"run_tests": run_tests, "get_git_diff": get_git_diff}


async def execute_python(node, ctx, step):
    return await FUNCTIONS[node.function](ctx)


async def execute_command(node, ctx, step):
    result = await ctx["command"](node.command)
    step.raw_output = result["output"]
    if result["exit_code"]:
        raise FactoryError("command_failed", f"Command exited with {result['exit_code']}")
    return result


def acp_parts(node, ctx, view, *, preview=False):
    parts = {}
    if node.inherit_prompt:
        profile = ctx["profiles"][node.profile]
        parts = ctx["workflow"].profile_parts(
            view["issue"], view["attempt"], prompt=profile.prompt, inherit_prompt=profile.inherit_prompt
        )
    # A future workspace, step status or result cannot be inferred before launch.
    deferred = preview and (
        view["issue"] is None
        or any(
            path[0] in {"workspace", "steps", "results"}
            for path in prompt_environment().from_string(node.prompt).global_variable_segments()
        )
    )
    parts["step"] = node.prompt if deferred else render_prompt(node.prompt, view)
    if ctx.get("history"):
        parts["history"] = ctx["history"]
    if ctx.get("correction"):
        parts["correction"] = "Operator correction:\n" + ctx["correction"]
    if node.outputs is not None:
        last = next(reversed(parts))
        parts[last] += "\nReturn only a JSON object matching this JSON Schema:\n" + json.dumps(
            output_schema(node.outputs).model_json_schema(), ensure_ascii=False
        )
    return parts, deferred


async def execute_acp(node, ctx, step):
    parts, _ = acp_parts(node, ctx, step.inputs["context"])
    prompt = "\n\n".join(parts.values())
    step.prompt = prompt
    step.raw_output = await ctx["acp"](node.profile, prompt, step)
    if node.outputs is None:
        return step.raw_output
    try:
        return json.loads(step.raw_output)
    except ValueError as exc:
        raise FactoryError("invalid_output", f"Invalid JSON: {exc}") from exc


async def execute_approval(node, ctx, step):
    step.title = node.title
    step.prompt = render_prompt(node.prompt, step.inputs["context"])
    step.artifacts = [
        item for name in dict.fromkeys(node.artifacts_from) for item in ctx["records"][name].artifacts
    ]
    return await ctx["approve"](step)


EXECUTORS = {
    "approval": execute_approval,
    "acp": execute_acp,
    "python": execute_python,
    "command": execute_command,
}


def validate_output(node, step, result):
    try:
        raw = json.dumps(result, ensure_ascii=False, allow_nan=False)
        if step.raw_output is None:
            step.raw_output = raw
        if node.outputs is not None:
            return output_schema(node.outputs).model_validate(result).model_dump(by_alias=True)
        return result
    except ValidationError as exc:
        details = exc.errors(include_input=False, include_url=False)
        raise FactoryError("invalid_output", str(details)) from exc
    except (TypeError, ValueError) as exc:
        raise FactoryError("invalid_output", "Expected JSON-serializable output") from exc


async def execute_workflow(workflow, ctx, save):
    dependencies = workflow.dependencies()
    records = {
        name: StepRun(step_id=name, type=workflow.steps[name].type, profile_id=workflow.steps[name].profile)
        for name in dependencies
    }
    for record in records.values():
        await save(record)
    for name, allowed in dependencies.items():
        node, step = workflow.steps[name], records[name]
        start = time.monotonic()
        try:
            # Expose only upstream values, even to templates using dynamic lookups.
            view = {k: ctx.get(k) for k in ("ticket", "workspace", "attempt")}
            view["issue"] = view["ticket"]
            for key in ("results", "steps"):
                view[key] = {d: v for d, v in ctx[key].items() if d in allowed}
            step.inputs = {**node.model_dump(exclude_none=True), "context": view}
            if not evaluate_when(node.when, view):
                step.status = "skipped"
            else:
                step.status = "running"
                await save(step)
                execution = {**ctx, **view}
                if node.type == "approval":
                    execution["records"] = {key: records[key] for key in allowed}
                result = await EXECUTORS[node.type](node, execution, step)
                result = validate_output(node, step, result)
                step.result, step.status = result, "completed"
                for spec in node.artifacts:
                    item = {"label": spec.label or spec.path}
                    try:
                        item.update(await ctx["collect"](spec))
                    except Exception:
                        item["error"] = (
                            "Pièce indisponible. Vérifiez le chemin, le point d’entrée, les secrets et les limites de taille."
                        )
                    step.artifacts.append(item)
            ctx["results"][name] = step.result
            ctx["steps"][name] = step.status
        except (Exception, asyncio.CancelledError) as exc:
            canceled = isinstance(exc, asyncio.CancelledError)
            step.status = "interrupted" if canceled else "failed"
            step.error = "Canceled" if canceled else ctx["error"](exc)["message"]
            ctx["steps"][name] = step.status
            for other in records.values():
                if other.status == "pending":
                    other.status = "blocked"
                    ctx["steps"][other.step_id] = other.status
                    await save(other)
            if canceled:
                raise
            raise FactoryError(getattr(exc, "code", "step_failed"), f"{name}: {step.error}") from exc
        finally:
            step.duration = time.monotonic() - start
            await save(step)
    return ctx
