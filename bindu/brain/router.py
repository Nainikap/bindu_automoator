"""Fast path vs LLM path.

The transcript is normalised (lower case, no punctuation, no leading wake
word or "please"). If it then exactly matches a phrase in commands.yaml it
becomes a one-step plan at once. "stop" / "cancel" stop the running command.
Everything else goes to the LLM planner.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from bindu.abilities.registry import Context
from bindu.brain.planner import PlanError, ValidPlan, validate

STOP_PHRASES = {"stop", "cancel", "abort", "stop it", "never mind", "nevermind"}
WAKE_WORDS = ("hey jarvis", "jarvis", "hey bindu", "bindu")
FILLERS = ("please", "can you", "could you", "ok", "okay")


def normalise(text: str) -> str:
    t = text.lower().replace("\u2019", "'")
    t = re.sub(r"[^\w\s']", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    changed = True
    while changed:
        changed = False
        for prefix in WAKE_WORDS + FILLERS:
            if t == prefix:
                break
            if t.startswith(prefix + " "):
                t = t[len(prefix) + 1 :]
                changed = True
    if t.endswith(" please"):
        t = t[: -len(" please")]
    return t


@dataclass
class Route:
    kind: str  # "fast", "llm", "stop" or "empty"
    text: str  # normalised text
    plan: ValidPlan | None = None


class Router:
    def __init__(self, commands: dict[str, dict[str, Any]], ctx: Context, max_steps: int = 8):
        self.fast: dict[str, ValidPlan] = {}
        problems = []
        for phrase, step in commands.items():
            try:
                self.fast[normalise(phrase)] = validate({"steps": [step]}, ctx, max_steps)
            except PlanError as e:
                problems.append(f"commands.yaml '{phrase}': {e}")
        if problems:
            raise ValueError("\n".join(problems))

    def route(self, text: str) -> Route:
        t = normalise(text)
        if not t:
            return Route("empty", t)
        if t in STOP_PHRASES:
            return Route("stop", t)
        plan = self.fast.get(t)
        if plan is not None:
            return Route("fast", t, plan)
        return Route("llm", t)
