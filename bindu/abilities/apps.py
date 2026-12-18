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
    try:
        ctx.backend.start_app(app["target"])
    except OSError as e:
        raise AbilityError(f"could not start {args.name}: {e}") from e

    title = app.get("window")
    if not title:
        return f"started {args.name}"
    deadline = time.monotonic() + WINDOW_TIMEOUT_S
    while not ctx.cancel.is_set():
        hwnd = ctx.backend.find_window(title)
        if hwnd:
            ctx.backend.focus_window(hwnd)
            return f"opened {args.name}"
        if time.monotonic() > deadline:
            return f"started {args.name}, window '{title}' not found"
        ctx.cancel.wait(0.25)
    return f"started {args.name}"
