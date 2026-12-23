"""`@ability` decorator, parameter schemas and risk levels.

Each ability is a Python function plus a description: name, description,
risk (safe | confirm | blocked) and a pydantic model for its arguments. The
JSON schema of that model is what the LLM reads, and the same model checks
every argument before anything runs.

Some arguments may only take values from a config list (apps, sites). Those
fields are declared with `choices=` so the LLM schema gets an `enum` and the
validator rejects anything else.
"""

from __future__ import annotations

import copy
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Literal

from pydantic import BaseModel, ValidationError

from bindu.abilities.backend import Backend

if TYPE_CHECKING:
    from bindu.abilities.installed import InstalledApps

Risk = Literal["safe", "confirm", "blocked"]


class AbilityError(Exception):
    """An ability could not do its job (app not found, window missing...)."""


class ArgsError(Exception):
    """Arguments failed validation. `problems` is a list of short messages.

    `retry` is False when asking the LLM again cannot help.
    """

    def __init__(self, problems: list[str], retry: bool = True):
        super().__init__("; ".join(problems))
        self.problems = problems
        self.retry = retry


@dataclass
class Context:
    """Everything an ability may use. Nothing else is reachable from an ability."""

    backend: Backend
    apps: dict[str, dict[str, str]] = field(default_factory=dict)
    sites: dict[str, str] = field(default_factory=dict)
    search: dict[str, str] = field(default_factory=dict)
    cancel: threading.Event = field(default_factory=threading.Event)
    installed: InstalledApps | None = None

    def choices(self, source: str) -> list[str]:
        if source == "apps":
            return sorted(self.apps)
        if source == "sites":
            return sorted(self.sites)
        if source == "engines":
            return sorted(self.search)
        raise KeyError(source)


AbilityFn = Callable[[Context, Any], "str | None"]


@dataclass
class Ability:
    name: str
    description: str
    params: type[BaseModel]
    func: AbilityFn
    risk: Risk | Callable[[Any], Risk] = "safe"
    choices: dict[str, str] = field(default_factory=dict)  # field -> Context.choices source
    resolve: Callable[[Context, Any], Any] | None = None  # turns spoken values into real ones

    def risk_for(self, args: BaseModel) -> Risk:
        return self.risk(args) if callable(self.risk) else self.risk

    @property
    def blocked(self) -> bool:
        return self.risk == "blocked"

    def json_schema(self, ctx: Context | None = None) -> dict[str, Any]:
        """Parameters as plain JSON schema, with enums filled from config."""
        schema = _inline_refs(self.params.model_json_schema())
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
        if ctx is not None:
            for name, source in self.choices.items():
                prop = schema["properties"][name]
                if prop.pop("anyOf", None):  # Optional[str]: leaving it out means null
                    prop.pop("default", None)
                    prop["type"] = "string"
                prop["enum"] = ctx.choices(source)
        return schema

    def parse_args(self, raw: Any, ctx: Context) -> BaseModel:
        if not isinstance(raw, dict):
            raise ArgsError([f"{self.name}: args must be an object"])
        try:
            args = self.params.model_validate(raw)
        except ValidationError as e:
            raise ArgsError([_format_error(self.name, err) for err in e.errors()]) from None
        problems = []
        for name, source in self.choices.items():
            value = getattr(args, name)
            allowed = ctx.choices(source)
            if value is not None and value not in allowed:
                problems.append(f"{self.name}.{name}: '{value}' is not one of {allowed}")
        if problems:
            raise ArgsError(problems)
        return self.resolve(ctx, args) if self.resolve else args


REGISTRY: dict[str, Ability] = {}


def ability(
    name: str,
    description: str,
    params: type[BaseModel],
    risk: Risk | Callable[[Any], Risk] = "safe",
    choices: dict[str, str] | None = None,
    resolve: Callable[[Context, Any], Any] | None = None,
) -> Callable[[AbilityFn], AbilityFn]:
    """Register a function as an ability."""

    def register(fn: AbilityFn) -> AbilityFn:
        if name in REGISTRY:
            raise ValueError(f"ability '{name}' registered twice")
        REGISTRY[name] = Ability(name, description, params, fn, risk, choices or {}, resolve)
        return fn

    return register


def offered() -> list[Ability]:
    """Abilities the LLM may use (everything not blocked), in registry order."""
    load_all()
    return [a for a in REGISTRY.values() if not a.blocked]


def get(name: str) -> Ability | None:
    load_all()
    return REGISTRY.get(name)


_loaded = False


def load_all() -> dict[str, Ability]:
    """Import every ability module once so their decorators run."""
    global _loaded
    if not _loaded:
        from bindu.abilities import apps, installed, keys, media, system, web, window  # noqa: F401

        _loaded = True
    return REGISTRY


def _format_error(ability_name: str, err: dict[str, Any]) -> str:
    loc = ".".join(str(p) for p in err.get("loc", ())) or "args"
    return f"{ability_name}.{loc}: {err.get('msg', 'invalid')}"


def _inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Replace $ref/$defs (from Enum fields) with the definitions themselves."""
    schema = copy.deepcopy(schema)
    defs = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                target = defs[node["$ref"].split("/")[-1]]
                merged = {**walk(target), **{k: v for k, v in node.items() if k != "$ref"}}
                merged.pop("title", None)
                return merged
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)
