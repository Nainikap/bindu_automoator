"""Plan schema and validation, and the LLM planning loop.

Rules checked before anything runs:
- 0..max_steps steps;
- every ability exists in the registry and is not blocked;
- args match that ability's parameters (types, ranges, lengths, allow-lists);
- an empty plan must carry a reason.

An invalid LLM plan is sent back once with the problems listed; if the second
answer is still invalid the command is rejected.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bindu.abilities import registry
from bindu.abilities.registry import ArgsError, Context, Risk


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ability: str
    args: dict[str, Any] = Field(default_factory=dict)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[Step] = Field(default_factory=list)
    reason: str = ""


@dataclass(frozen=True)
class ValidStep:
    index: int
    ability: str
    args: BaseModel
    risk: Risk

    def describe(self) -> str:
        args = self.args.model_dump(exclude_none=True)
        inner = ", ".join(f"{k}={v!r}" for k, v in args.items())
        return f"{self.ability}({inner})"


@dataclass(frozen=True)
class ValidPlan:
    steps: list[ValidStep]
    reason: str = ""

    @property
    def risky(self) -> list[ValidStep]:
        return [s for s in self.steps if s.risk == "confirm"]

    def as_dict(self) -> dict[str, Any]:
        return {
            "steps": [
                {"ability": s.ability, "args": s.args.model_dump(exclude_none=True)} for s in self.steps
            ],
            "reason": self.reason,
        }


class PlanError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def validate(raw: Any, ctx: Context, max_steps: int = 8) -> ValidPlan:
    """Check a plan (dict, JSON string or Plan) and return it parsed, or raise PlanError."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as e:
            raise PlanError([f"not valid JSON: {e.msg}"]) from None
    if isinstance(raw, dict):
        raw = _expand_compact(raw)
    try:
        plan = raw if isinstance(raw, Plan) else Plan.model_validate(raw)
    except ValidationError as e:
        raise PlanError([f"plan.{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]) from None

    problems: list[str] = []
    if len(plan.steps) > max_steps:
        problems.append(f"{len(plan.steps)} steps; the limit is {max_steps}")
    if not plan.steps and not plan.reason.strip():
        problems.append("an empty plan needs a reason")

    steps: list[ValidStep] = []
    for i, step in enumerate(plan.steps):
        ability = registry.get(step.ability)
        if ability is None:
            problems.append(f"step {i}: unknown ability '{step.ability}'")
            continue
        if ability.blocked:
            problems.append(f"step {i}: ability '{step.ability}' is not allowed")
            continue
        try:
            args = ability.parse_args(step.args, ctx)
        except ArgsError as e:
            problems.extend(f"step {i}: {p}" for p in e.problems)
            continue
        steps.append(ValidStep(i, ability.name, args, ability.risk_for(args)))

    if problems:
        raise PlanError(problems)
    return ValidPlan(steps, plan.reason.strip())


def _expand_compact(raw: dict[str, Any]) -> dict[str, Any]:
    """Accept the compact {"<ability>": {args}} step form the LLM writes."""
    steps = raw.get("steps")
    if not isinstance(steps, list):
        return raw
    out = []
    for step in steps:
        if isinstance(step, dict) and "ability" not in step and len(step) == 1:
            (name, args), = step.items()
            out.append({"ability": name, "args": args if args is not None else {}})
        else:
            out.append(step)
    return {**raw, "steps": out}


# --- LLM planning loop ---------------------------------------------------------


class ChatClient(Protocol):
    def chat(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> str: ...


@dataclass
class PlanOutcome:
    plan: ValidPlan | None
    status: str  # "ok", "not_understood" or "rejected"
    problems: list[str]
    attempts: int


class Planner:
    """Asks the LLM for a plan, validates it, retries once with the errors."""

    def __init__(self, client: ChatClient, ctx: Context, max_steps: int = 8):
        from bindu.brain import prompts

        self.client = client
        self.ctx = ctx
        self.max_steps = max_steps
        self.system_prompt = prompts.system_prompt(ctx, max_steps)
        self.schema = prompts.plan_schema(ctx, max_steps)

    def warm_up(self) -> None:
        """Load the model and cache the system prompt (see OllamaClient.warm_up)."""
        self.client.warm_up(self.system_prompt)

    def plan(self, text: str) -> PlanOutcome:
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": text},
        ]
        problems: list[str] = []
        for attempt in (1, 2):
            answer = self.client.chat(messages, self.schema)
            try:
                plan = validate(answer, self.ctx, self.max_steps)
            except PlanError as e:
                problems = e.problems
                messages += [
                    {"role": "assistant", "content": answer},
                    {
                        "role": "user",
                        "content": "That plan is invalid:\n- " + "\n- ".join(problems)
                        + "\nReturn a corrected plan as JSON, using only the listed abilities and values.",
                    },
                ]
                continue
            if not plan.steps:
                return PlanOutcome(plan, "not_understood", [plan.reason], attempt)
            return PlanOutcome(plan, "ok", [], attempt)
        return PlanOutcome(None, "rejected", problems, 2)
