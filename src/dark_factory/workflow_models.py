from __future__ import annotations

from functools import lru_cache
from graphlib import TopologicalSorter
from typing import Annotated, Any, Literal

import yaml
from liquid.exceptions import LiquidError
from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from .config import prompt_environment
from .domain import FactoryError
from .runtime.container_ops import document_path

Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z_][a-zA-Z0-9_-]*$")]


def output_type(spec: str):
    types = {"string": str, "boolean": bool, "integer": int, "number": float, "object": dict}
    if spec.startswith("list[") and spec.endswith("]"):
        return list[output_type(spec[5:-1])]
    if spec not in types:
        raise ValueError(f"Unknown output type: {spec}")
    return types[spec]


def output_schema(outputs):
    # Aliases allow JSON keys such as "model_dump" without shadowing BaseModel methods.
    return create_model(
        "Output",
        __config__=ConfigDict(strict=True, extra="forbid"),
        **{
            f"field_{i}": (output_type(spec), Field(alias=key))
            for i, (key, spec) in enumerate(outputs.items())
        },
    )


class ArtifactDefinition(BaseModel, extra="forbid"):
    path: str
    entrypoint: str | None = None
    label: str | None = None

    @model_validator(mode="after")
    def paths(self):
        self.path = document_path(self.path.removesuffix("/"))
        if self.entrypoint is not None:
            document_path(self.entrypoint)
        return self


class StepDefinition(BaseModel, extra="forbid"):
    type: Literal["acp", "python", "command", "approval"]
    title: str | None = None
    artifacts_from: list[Identifier] = Field(default_factory=list)
    artifacts: list[ArtifactDefinition] = Field(default_factory=list, max_length=10)
    skills: list[str] = Field(default_factory=list)
    profile: str | None = None
    function: str | None = None
    command: list[str] | None = None
    depends_on: list[str] = Field(default_factory=list)
    prompt: str | None = None
    inherit_prompt: bool = False
    when: str | None = None
    outputs: dict[str, str] | None = None

    @model_validator(mode="after")
    def parameters(self):
        if self.type == "approval":
            allowed = {"type", "title", "prompt", "depends_on", "when", "artifacts_from"}
            if (
                self.model_fields_set - allowed
                or not (self.title or "").strip()
                or not (self.prompt or "").strip()
            ):
                raise ValueError("Approval requires title and prompt, without executor parameters")
            return self
        if self.model_fields_set & {"title", "artifacts_from"}:
            raise ValueError("Only approvals accept title and artifacts_from")
        if self.type != "acp" and "inherit_prompt" in self.model_fields_set:
            raise ValueError("Only ACP steps accept inherit_prompt")
        if self.type != "acp" and "skills" in self.model_fields_set:
            raise ValueError("Only ACP steps accept skills")
        params = {"acp": self.profile, "python": self.function, "command": self.command}
        if not params[self.type] or any(v is not None for k, v in params.items() if k != self.type):
            raise ValueError(f"Invalid parameters for {self.type}")
        if self.command and not self.command[0].strip():
            raise ValueError("Empty executable")
        if self.type == "acp":
            if not self.prompt or not self.prompt.strip():
                raise ValueError("ACP prompt required")
        elif self.prompt is not None:
            raise ValueError("Only ACP steps accept prompts")
        if self.outputs is not None:
            for spec in self.outputs.values():
                output_type(spec)
        return self


class WorkflowDefinition(BaseModel, extra="forbid"):
    id: Identifier
    steps: dict[Identifier, StepDefinition] = Field(min_length=1)

    def dependencies(self):
        graph = {name: step.depends_on for name, step in self.steps.items()}
        ancestors = {}
        for name in TopologicalSorter(graph).static_order():
            if name not in graph:
                raise ValueError(f"Unknown dependency: {name}")
            ancestors[name] = set(graph[name]).union(*(ancestors[d] for d in graph[name]))
        return ancestors

    @model_validator(mode="after")
    def references(self):
        for name, allowed in self.dependencies().items():
            step = self.steps[name]
            if not set(step.artifacts_from) <= allowed:
                raise ValueError(f"{name}: artifacts_from must reference ancestors")
            paths = [step.when.split(".")] if step.when is not None else []
            if step.prompt:
                paths.extend(prompt_environment().from_string(step.prompt).global_variable_segments())
            for path in paths:
                if path[0] in ("results", "steps") and (
                    len(path) < 2 or not isinstance(path[1], str) or path[1] not in allowed
                ):
                    raise ValueError(f"{name}: undeclared dependency {path}")
        return self


class StepRun(BaseModel):
    step_id: str
    type: str
    title: str | None = None
    approval_id: str | None = None
    decision: dict | None = None
    status: Literal[
        "waiting_approval",
        "waiting_capacity",
        "pending",
        "running",
        "completed",
        "skipped",
        "blocked",
        "failed",
        "interrupted",
    ] = "pending"
    artifacts: list[dict] = Field(default_factory=list)
    inputs: dict = Field(default_factory=dict)
    prompt: str | None = None
    result: Any = None
    raw_output: str | None = None
    error: str | None = None
    duration: float | None = None
    logs: list[dict] = Field(default_factory=list)
    tokens: dict | None = None
    session_id: str | None = None
    profile_id: str | None = None
    agent_command: list[str] | None = None
    model: str | None = None
    agent_info: dict | None = None
    resume_capabilities: dict | None = None


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError(f"Duplicate YAML key near line {node.start_mark.line + 1}")
        return mapping


@lru_cache(maxsize=8)
def load_workflows(text: str, profiles: frozenset[str], functions: frozenset[str], skills=frozenset()):
    """Read-only definitions shared across polling ticks, keyed by YAML and available names."""
    definitions = {}
    try:
        for doc in yaml.load_all(text, Loader=UniqueLoader):
            flow = WorkflowDefinition.model_validate(doc)
            if "workflow:" + flow.id in profiles:
                raise ValueError(f"Workflow target conflicts with profile workflow:{flow.id}")
            if flow.id in definitions:
                raise ValueError(f"Duplicate workflow: {flow.id}")
            for name, step in flow.steps.items():
                for key in step.skills:
                    if key not in skills:
                        raise ValueError(f"{name}: unknown skill {key}")
                if step.profile and step.profile not in profiles:
                    raise ValueError(f"{name}: unknown profile {step.profile}")
                if step.function and step.function not in functions:
                    raise ValueError(f"{name}: unknown function {step.function}")
            definitions[flow.id] = flow
    except (ValueError, yaml.YAMLError, LiquidError, RecursionError) as exc:
        raise FactoryError("workflow_invalid", str(exc)) from exc
    return definitions
