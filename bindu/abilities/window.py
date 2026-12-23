"""`window`: minimize, maximize, close, switch, show_desktop.

minimize, maximize and close act on the active window, or on `app` if named.
Closing "this window" asks first; closing a named app does not (it still offers
to save unsaved work itself).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from bindu.abilities.registry import AbilityError, Context, ability


class WindowArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["minimize", "maximize", "close", "switch", "show_desktop"]
    app: str | None = None

    @model_validator(mode="after")
    def _app_fits_action(self) -> "WindowArgs":
        if self.app and self.action in ("switch", "show_desktop"):
            raise ValueError(f"{self.action} takes no app; use open_app to bring an app to the front")
        return self


@ability(
    "window",
    "Control the active window, or the named app's window: minimize, maximize, close, switch to the previous window, or show the desktop.",
    WindowArgs,
    risk=lambda args: "confirm" if args.action == "close" and args.app is None else "safe",
    choices={"app": "apps"},
)
def window(ctx: Context, args: WindowArgs) -> None:
    if args.app is None:
        ctx.backend.window_action(args.action)
        return
    app = ctx.apps[args.app]
    hwnd = ctx.backend.find_app_window(app.get("window") or args.app, app["target"])
    if not hwnd:
        raise AbilityError(f"no open {args.app} window")
    ctx.backend.window_action(args.action, hwnd)
