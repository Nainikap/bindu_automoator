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
import re
from dataclasses import dataclass, replace
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bindu.abilities import registry
from bindu.abilities.registry import ArgsError, Context, Risk
from bindu.names import spoken_forms, words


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
    def __init__(self, problems: list[str], retry: bool = True):
        super().__init__("; ".join(problems))
        self.problems = problems
        self.retry = retry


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

    retry = True
    steps: list[ValidStep] = []
    for i, step in enumerate(plan.steps):
        listed = str(step.args.get("name", "")).lower()
        if step.ability == "open_installed_app" and listed in ctx.apps:
            step = Step(ability="open_app", args={"name": listed})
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
            retry = retry and e.retry
            continue
        risk = ability.risk_for(args)
        if closes_unlisted(ability.name, args, ctx):
            risk = "confirm"
        steps.append(ValidStep(i, ability.name, args, risk))

    if problems:
        raise PlanError(problems, retry)
    return ValidPlan(steps, plan.reason.strip())


def closes_unlisted(ability: str, args: BaseModel, ctx: Context) -> bool:
    return ability == "window" and args.action == "close" and args.app is not None and args.app not in ctx.apps


_MEANS_ACTIVE_WINDOW = re.compile(r"\b(?:this|that|it|windows?|current|active|screen|tab)\b", re.IGNORECASE)


def _lost_app_name(plan: ValidPlan, text: str) -> bool:
    """The plan acts on the active window, but the user did not say "this window" or the like.

    "close claude" must never become "close whatever is in front".
    """
    def on_active_window(s: ValidStep) -> bool:
        if s.ability == "window":
            return s.args.app is None and s.args.action in ("close", "minimize", "maximize")
        return s.ability == "press_keys" and {"alt", "f4"} <= set(s.args.keys)

    return any(map(on_active_window, plan.steps)) and not _MEANS_ACTIVE_WINDOW.search(text)


def ask_first(plan: ValidPlan) -> ValidPlan:
    """The same plan, but it waits for confirmation."""
    return replace(plan, steps=[replace(s, risk="confirm") for s in plan.steps])


def _ask_about_guesses(plan: ValidPlan, text: str, ctx: Context) -> ValidPlan:
    """Confirm any step whose app or site was not actually said (misheard, or the LLM's guess)."""
    said = "".join(words(text))

    def heard(name: str) -> bool:
        names = (name, str(ctx.apps.get(name, {}).get("window") or name))
        return any(form in said for n in names for form in spoken_forms(n))

    steps = []
    for s in plan.steps:
        name = {"open_app": "name", "open_url": "site", "window": "app"}.get(s.ability)
        value = getattr(s.args, name) if name else None
        steps.append(replace(s, risk="confirm") if value and not heard(value) else s)
    return replace(plan, steps=steps)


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
        self.client = client
        self.ctx = ctx
        self.max_steps = max_steps
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the prompt after the app list changed."""
        from bindu.brain import prompts

        self.system_prompt = prompts.system_prompt(self.ctx, self.max_steps)
        self.schema = prompts.plan_schema(self.ctx, self.max_steps)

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
                if not e.retry:
                    return PlanOutcome(None, "rejected", problems, attempt)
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
            if _lost_app_name(plan, text):
                return PlanOutcome(None, "rejected", ["could not tell which app's window was meant"], attempt)
            return PlanOutcome(_ask_about_guesses(plan, text, self.ctx), "ok", [], attempt)
        return PlanOutcome(None, "rejected", problems, 2)
