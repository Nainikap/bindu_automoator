"""`open_app`: launch an app from apps.yaml and bring its window to the front."""

from __future__ import annotations

import time

from pydantic import BaseModel, ConfigDict, Field

from bindu.abilities.registry import AbilityError, Context, ability

WINDOW_TIMEOUT_S = 6.0


class OpenAppArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(description="Friendly app name.")


@ability(
    "open_app",
    "Open a desktop application by its friendly name and bring it to the front.",
    OpenAppArgs,
    choices={"name": "apps"},
)
def open_app(ctx: Context, args: OpenAppArgs) -> str:
    app = ctx.apps[args.name]
    return launch(ctx, args.name, app["target"], app.get("window"))


def launch(ctx: Context, name: str, target: str, title: str | None) -> str:
    """Start `target` and bring the window whose title contains `title` to the front."""
    try:
        ctx.backend.start_app(target)
    except OSError as e:
        raise AbilityError(f"could not start {name}: {e}") from e

    if not title:
        return f"started {name}"
    deadline = time.monotonic() + WINDOW_TIMEOUT_S
    while not ctx.cancel.is_set():
        hwnd = ctx.backend.find_window(title)
        if hwnd:
            ctx.backend.focus_window(hwnd)
            return f"opened {name}"
        if time.monotonic() > deadline:
            return f"started {name}, window '{title}' not found"
        ctx.cancel.wait(0.25)
    return f"started {name}"
