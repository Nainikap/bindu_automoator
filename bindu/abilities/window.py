"""`window`: minimize, maximize, close, switch, show_desktop. close = confirm."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from bindu.abilities.registry import Context, ability


class WindowArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["minimize", "maximize", "close", "switch", "show_desktop"]


@ability(
    "window",
    "Control the active window: minimize, maximize, close, switch to the previous window, or show the desktop. close asks the user to confirm.",
    WindowArgs,
    risk=lambda args: "confirm" if args.action == "close" else "safe",
)
def window(ctx: Context, args: WindowArgs) -> None:
    ctx.backend.window_action(args.action)
