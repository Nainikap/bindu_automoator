"""Builds the system prompt and the plan JSON schema from the ability registry.

Only abilities whose risk is not `blocked` are shown to the LLM. Allowed apps
and sites are filled in from apps.yaml and sites.yaml, so the model can only
pick values that will pass validation.
"""

from __future__ import annotations

import json
from typing import Any

from bindu.abilities import registry
from bindu.abilities.registry import Context

EXAMPLES: list[tuple[str, dict[str, Any]]] = [
    (
        "open notepad and type milk eggs bread",
        {
            "steps": [
                {"ability": "open_app", "args": {"name": "notepad"}},
                {"ability": "type_text", "args": {"text": "milk, eggs, bread"}},
            ]
        },
    ),
    (
        "search youtube for relaxing piano and turn the volume down a little",
        {
            "steps": [
                {"ability": "web_search", "args": {"query": "relaxing piano", "engine": "youtube"}},
                {"ability": "set_volume", "args": {"change": -10}},
            ]
        },
    ),
    (
        "open youtube and search for cat videos",
        {"steps": [{"ability": "web_search", "args": {"query": "cat videos", "engine": "youtube"}}]},
    ),
    (
        "book me a flight to delhi",
        {"steps": [], "reason": "Booking flights is not one of my abilities."},
    ),
]


def to_compact(plan: dict[str, Any]) -> dict[str, Any]:
    """{"ability": a, "args": x} steps -> {a: x}: fewer tokens for the model to write."""
    out: dict[str, Any] = {"steps": [{s["ability"]: s.get("args", {})} for s in plan.get("steps", [])]}
    if plan.get("reason"):
        out["reason"] = plan["reason"]
    return out


def _type_of(prop: dict[str, Any]) -> str:
    if "enum" in prop:
        return "one of " + "|".join(str(v) for v in prop["enum"])
    if "anyOf" in prop:  # Optional[X]
        inner = [p for p in prop["anyOf"] if p.get("type") != "null"]
        return _type_of({**inner[0], **{k: v for k, v in prop.items() if k != "anyOf"}}) if inner else "any"
    t = prop.get("type", "any")
    if t == "array":
        return f"list of {_type_of(prop.get('items', {}))}"
    lo, hi = prop.get("minimum"), prop.get("maximum")
    if lo is not None and hi is not None:
        return f"{t} {lo}..{hi}"
    if "maxLength" in prop:
        return f"{t} (max {prop['maxLength']} chars)"
    return t


def signature(ability: registry.Ability, ctx: Context) -> str:
    schema = ability.json_schema(ctx)
    required = set(schema.get("required", []))
    parts = []
    for name, prop in schema.get("properties", {}).items():
        opt = "" if name in required else "?"
        parts.append(f"{name}{opt}: {_type_of(prop)}")
    return f"{ability.name}({', '.join(parts)})"


# Hints where the signature alone is ambiguous. The prompt is read once at
# start-up and cached (see OllamaClient.warm_up); keep it short all the same.
HINTS = {
    "open_installed_app": "any app or program not listed in open_app, e.g. \"spotify\"",
    "open_url": "open a listed website; prefer this over opening a browser",
    "web_search": "search the web or YouTube",
    "press_keys": "shortcut in the active window, e.g. [\"ctrl\",\"s\"] = save, [\"pagedown\"] = next page",
    "set_volume": "level = exact; change = up/down (a bit 10, a lot 30)",
    "window": "app = the app the user named, any app; leave it out only for \"this window\"; switch = previous window",
    "media": "next = skip this song; previous = go back a song",
    "wait": "only if the user asks to wait",
}


def system_prompt(ctx: Context, max_steps: int = 8) -> str:
    lines = []
    for a in registry.offered():
        hint = HINTS.get(a.name)
        lines.append(f"- {signature(a, ctx)}" + (f": {hint}" if hint else ""))
    examples = "\n".join(
        f"{text} -> {json.dumps(to_compact(plan), ensure_ascii=False)}" for text, plan in EXAMPLES
    )
    return f"""Turn a spoken command for a Windows laptop into JSON steps.
Abilities ("?" = optional; use only listed values):
{chr(10).join(lines)}
Rules: each step is {{"<ability>": {{args}}}}; at most {max_steps} steps, as few as possible. open_app already waits for the window, so type straight after. type_text types only what was asked. Speech recognition may garble words; read sensibly. If unclear or impossible, return {{"steps": [], "reason": "<why>"}}; never guess.
Examples:
{examples}"""


def plan_schema(ctx: Context, max_steps: int = 8) -> dict[str, Any]:
    """JSON schema for Ollama's `format`. Each step is {"<ability>": {args}} (see to_compact)."""
    variants = []
    for a in registry.offered():
        variants.append(
            {
                "type": "object",
                "properties": {a.name: a.json_schema(ctx)},
                "required": [a.name],
                "additionalProperties": False,
            }
        )
    return {
        "type": "object",
        "properties": {
            "steps": {"type": "array", "maxItems": max_steps, "items": {"anyOf": variants}},
            "reason": {"type": "string"},
        },
        "required": ["steps"],
    }
