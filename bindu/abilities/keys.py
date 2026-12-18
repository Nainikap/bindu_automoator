"""Keyboard and mouse: `press_keys`, `type_text`, `scroll`, `wait`."""

from __future__ import annotations

import string
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from bindu.abilities.registry import Context, ability

MAX_TEXT = 500

# The Windows key is left out on purpose: Win, Win+R and Win+X lead to a run
# box or a shell, which would get around the "no shell" rule.
ALLOWED_KEYS = (
    set(string.ascii_lowercase)
    | set(string.digits)
    | {f"f{i}" for i in range(1, 13)}
    | {
        "ctrl", "alt", "shift",
        "enter", "esc", "tab", "space", "backspace", "delete", "insert",
        "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
        "printscreen", "capslock",
        ",", ".", "/", ";", "'", "[", "]", "-", "=", "`", "\\",
    }
)
KEY_ALIASES = {
    "control": "ctrl", "escape": "esc", "return": "enter", "del": "delete",
    "page_up": "pageup", "page_down": "pagedown", "pgup": "pageup", "pgdn": "pagedown",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
    "spacebar": "space",
}
MODIFIERS = {"ctrl", "alt", "shift"}


class PressKeysArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keys: list[str] = Field(
        min_length=1, max_length=4,
        description='Keys pressed together, modifiers first, e.g. ["ctrl", "s"] or ["pagedown"].',
    )

    @field_validator("keys")
    @classmethod
    def known_keys(cls, keys: list[str]) -> list[str]:
        out = []
        for key in keys:
            k = KEY_ALIASES.get(key.strip().lower(), key.strip().lower())
            if k not in ALLOWED_KEYS:
                raise ValueError(f"key '{key}' is not allowed")
            out.append(k)
        if len(set(out)) != len(out):
            raise ValueError("a key is repeated")
        return sorted(out, key=lambda k: k not in MODIFIERS)  # modifiers first


def _press_keys_risk(args: PressKeysArgs) -> str:
    keys = set(args.keys)
    if {"alt", "f4"} <= keys:  # closes the window, maybe with unsaved work
        return "confirm"
    if {"shift", "delete"} <= keys:  # permanent delete in Explorer
        return "confirm"
    return "safe"


@ability(
    "press_keys",
    "Press one key or a keyboard shortcut in the active window.",
    PressKeysArgs,
    risk=_press_keys_risk,
)
def press_keys(ctx: Context, args: PressKeysArgs) -> None:
    ctx.backend.hotkey(args.keys)


class TypeTextArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_TEXT, description="Text to type into the active window.")


@ability("type_text", "Type text into the active window, as if on the keyboard.", TypeTextArgs)
def type_text(ctx: Context, args: TypeTextArgs) -> None:
    ctx.backend.type_text(args.text)


class ScrollArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    direction: Literal["up", "down", "left", "right"]
    amount: int = Field(5, ge=1, le=20, description="Mouse-wheel notches, 1-20.")


@ability("scroll", "Scroll the window under the mouse pointer.", ScrollArgs)
def scroll(ctx: Context, args: ScrollArgs) -> None:
    ctx.backend.scroll(args.direction, args.amount)


class WaitArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seconds: float = Field(ge=0.2, le=5, description="Seconds to wait, 0.2-5.")


@ability("wait", "Wait, for example for an app or page to finish opening.", WaitArgs)
def wait(ctx: Context, args: WaitArgs) -> None:
    ctx.backend.sleep(args.seconds, ctx.cancel)
