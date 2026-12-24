"""`window`: minimize, maximize, close, switch, show_desktop.

minimize, maximize and close act on the active window, or on `app` if named.
`app` may be any installed app. Closing "this window" or an app that is not on
the list asks first; closing a listed app does not (it still offers to save
unsaved work itself).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from bindu.abilities.installed import app_target
from bindu.abilities.registry import AbilityError, ArgsError, Context, ability


class WindowArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["minimize", "maximize", "close", "switch", "show_desktop"]
    app: str | None = None

    @model_validator(mode="after")
    def _app_fits_action(self) -> "WindowArgs":
        if self.app and self.action in ("switch", "show_desktop"):
            raise ValueError(f"{self.action} takes no app; use open_app to bring an app to the front")
        return self


def _resolve(ctx: Context, args: WindowArgs) -> WindowArgs:
    """Turn the spoken app name into a listed key or an installed app's real name."""
    if args.app is None or args.app.lower() in ctx.apps:
        return args.model_copy(update={"app": args.app and args.app.lower()})
    if args.app.lower() in ctx.sites:
        raise ArgsError([f"{args.app} is a website, not an app window"], retry=False)
    name = ctx.installed.find(args.app) if ctx.installed else None
    if name is None:
        raise ArgsError([f"no installed app is called '{args.app}'"], retry=False)
    return args.model_copy(update={"app": name.lower() if name.lower() in ctx.apps else name})


@ability(
    "window",
    "Control the active window, or the named app's window: minimize, maximize, close, switch to the previous window, or show the desktop.",
    WindowArgs,
    risk=lambda args: "confirm" if args.action == "close" and args.app is None else "safe",
    resolve=_resolve,
)
def window(ctx: Context, args: WindowArgs) -> None:
    if args.app is None:
        ctx.backend.window_action(args.action)
        return
    app = ctx.apps.get(args.app) or {"target": app_target(ctx.installed.app_id(args.app))}
    hwnd = ctx.backend.find_app_window(app.get("window") or args.app, app["target"])
    if not hwnd:
        raise AbilityError(f"no open {args.app} window")
    ctx.backend.window_action(args.action, hwnd)
