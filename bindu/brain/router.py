"""Fast path vs LLM path.

The transcript is normalised (lower case, no punctuation, no leading wake
word or "please"). Then, in order:
1. "stop" / "cancel" stop the running command;
2. an exact phrase from commands.yaml becomes its one-step plan;
3. "open <x>" where x is not listed is looked up among the installed apps
   (asks first, unless that app is already listed and was clearly named);
4. a few common single-step shapes are recognised directly: "open <app or
   site>", "close <app>", "search [youtube] for <x>", "set the volume to <n>",
   "type <text>", and several of these joined by "and" / "then";
5. everything else goes to the LLM planner.
Steps 2 to 4 take milliseconds; the LLM takes seconds, so the fast path is
worth widening for anything said often.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from bindu.abilities.registry import Context
from bindu.brain.planner import PlanError, ValidPlan, ask_first, validate
from bindu.names import score, spoken_forms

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


def _squash(name: str) -> str:
    return name.replace(" ", "")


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

        self.ctx = ctx
        self.max_steps = max_steps
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the names after the app list changed."""
        ctx = self.ctx
        # "open X": apps by key or window title ("file explorer"), sites by key.
        # Compared without spaces: Whisper writes "Chat GPT" for "chatgpt".
        targets: dict[str, dict] = {}
        for key, app in list(ctx.apps.items()):
            for name in spoken_forms(key) | spoken_forms(str(app.get("window") or "")):
                targets.setdefault(name, {"ability": "open_app", "args": {"name": key}})
        for key in ctx.sites:
            targets.setdefault(_squash(key), {"ability": "open_url", "args": {"site": key}})
        self.open_targets = targets

    def route(self, text: str) -> Route:
        t = normalise(text)
        if not t:
            return Route("empty", t)
        if t in STOP_PHRASES:
            return Route("stop", t)
        plan = self.fast.get(t)
        if plan is None:
            plan = self._pattern(t) or self._several(t)
        if plan is not None:
            return Route("fast", t, plan)
        return Route("llm", t)

    def _installed(self, said: str, step: dict[str, Any], arg: str) -> ValidPlan | None:
        """`step` for an app that is not listed under this name: look among the installed ones."""
        name = self.ctx.installed.find(said) if self.ctx.installed else None
        if name is None:
            return None
        plan = validate({"steps": [{**step, "args": {**step["args"], arg: name}}]}, self.ctx)
        # "zoom" for the listed "Zoom Workplace" is clear; "northpad" for Notepad is a guess
        return plan if score(said, name) >= 1 else ask_first(plan)

    def _several(self, t: str) -> ValidPlan | None:
        """"X and Y": only if every part is a fast command by itself."""
        m = re.fullmatch(r"open youtube and search (?:for )?(.+)", t)
        if m:
            return self._pattern(f"search youtube for {m.group(1)}")
        parts = re.split(r" (?:and then|and|then) ", t)
        if not 2 <= len(parts) <= self.max_steps:
            return None
        steps = []
        for i, part in enumerate(parts):
            if i < len(parts) - 1 and re.match(r"(?:type|google|look up|.*\bsearch)\b", part):
                return None  # "type salt and pepper": the "and" may belong to the text
            plan = self.fast.get(part) or self._pattern(part)
            if plan is None:
                return None
            steps += plan.steps
        return ValidPlan([replace(s, index=i) for i, s in enumerate(steps)])

    def _pattern(self, t: str) -> ValidPlan | None:
        if re.search(r"\b(and|then|after|before)\b", t):
            return None  # more than one thing: let the LLM plan it
        step = None
        m = re.fullmatch(r"(?:open|launch|start|go to)(?: up)? (?:the |my )?(.+?)(?: app| application| website| site)?", t)
        if m:
            step = self.open_targets.get(_squash(m.group(1)))
            if step is None:
                return self._installed(m.group(1), {"ability": "open_installed_app", "args": {}}, "name")
        if step is None:
            m = re.fullmatch(r"(close|minimize|maximize) (?:the |my )?(.+?)(?: app| application| window)?", t)
            if m and not re.search(r"\b(?:this|that|it|windows?|tabs?|all|everything)\b", m.group(2)):
                target = self.open_targets.get(_squash(m.group(2)))
                if target is None:
                    return self._installed(m.group(2), {"ability": "window", "args": {"action": m.group(1)}}, "app")
                if target["ability"] == "open_app":
                    step = {"ability": "window", "args": {"action": m.group(1), "app": target["args"]["name"]}}
        if step is None:
            m = (re.fullmatch(r"search (?:on )?youtube for (.+)", t)
                 or re.fullmatch(r"search (?:for )?(.+?) on youtube", t)
                 or re.fullmatch(r"youtube search (?:for )?(.+)", t))
            if m:
                step = {"ability": "web_search", "args": {"query": m.group(1), "engine": "youtube"}}
        if step is None:
            m = (re.fullmatch(r"(?:google|look up|search google for|search for|search) (?!youtube\b)(.+?)(?: on google)?", t))
            if m:
                step = {"ability": "web_search", "args": {"query": m.group(1), "engine": "google"}}
        if step is None:
            m = re.fullmatch(r"(?:set |turn )?(?:the )?volume (?:to |at )?(\d{1,3})(?: percent)?", t)
            if m and int(m.group(1)) <= 100:
                step = {"ability": "set_volume", "args": {"level": int(m.group(1))}}
        if step is None:
            m = re.fullmatch(r"type (.+)", t)
            if m:
                step = {"ability": "type_text", "args": {"text": m.group(1)}}
        if step is None:
            return None
        if step["ability"] == "web_search":  # "google the weather" -> "weather"
            step["args"]["query"] = re.sub(r"^(?:the|a|an) ", "", step["args"]["query"])
        try:
            return validate({"steps": [step]}, self.ctx, self.max_steps)
        except PlanError:
            return None
