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
                {"ability": "wait", "args": {"seconds": 1}},
                {"ability": "type_text", "args": {"text": "milk, eggs, bread"}},
            ],
            "reason": "",
        },
    ),
    (
        "search youtube for relaxing piano and turn the volume down a little",
        {
            "steps": [
                {"ability": "web_search", "args": {"query": "relaxing piano", "engine": "youtube"}},
                {"ability": "set_volume", "args": {"change": -10}},
            ],
            "reason": "",
        },
    ),
    (
        "book me a flight to delhi",
        {"steps": [], "reason": "Booking flights is not one of my abilities."},
    ),
]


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


def system_prompt(ctx: Context, max_steps: int = 8) -> str:
    lines = []
    for a in registry.offered():
        note = " [asks the user to confirm]" if a.risk == "confirm" else ""
        lines.append(f"- {signature(a, ctx)}: {a.description}{note}")
    examples = "\n".join(
        f"User: {text}\nJSON: {json.dumps(plan, ensure_ascii=False)}" for text, plan in EXAMPLES
    )
    return f"""You control a Windows laptop for the user. Turn the user's spoken command into a short plan of steps.

Abilities (use ONLY these, with ONLY the listed values; "?" means optional):
{chr(10).join(lines)}

Rules:
- Return JSON only: {{"steps": [{{"ability": ..., "args": {{...}}}}], "reason": ""}}.
- At most {max_steps} steps, in the order they should happen.
- open_app brings the app to the front. Add a wait of about 1 second before typing into an app you just opened.
- type_text: type what the user asked for, with natural punctuation. Do not add anything else.
- Keyboard shortcuts go in press_keys, modifiers first, e.g. save is ["ctrl", "s"].
- A website that is not in the open_url list: use web_search instead.
- set_volume: use level for an exact number, change for "up"/"down" (a little = 10, a lot = 30).
- The text comes from speech recognition and may contain small mistakes; read it sensibly.
- If the command is unclear, unsafe, or impossible with these abilities, return no steps and give a short reason. Never guess.

Examples:
{examples}"""


def plan_schema(ctx: Context, max_steps: int = 8) -> dict[str, Any]:
    """JSON schema for Ollama's `format`: each step is one ability with its own args."""
    variants = []
    for a in registry.offered():
        variants.append(
            {
                "type": "object",
                "properties": {
                    "ability": {"type": "string", "enum": [a.name]},
                    "args": a.json_schema(ctx),
                },
                "required": ["ability", "args"],
            }
        )
    return {
        "type": "object",
        "properties": {
            "steps": {"type": "array", "maxItems": max_steps, "items": {"anyOf": variants}},
            "reason": {"type": "string"},
        },
        "required": ["steps", "reason"],
    }
