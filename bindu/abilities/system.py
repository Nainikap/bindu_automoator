"""`system`: lock, sleep, shutdown, restart. lock = safe, the rest confirm."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from bindu.abilities.registry import Context, ability


class SystemArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["lock", "sleep", "shutdown", "restart"]


@ability(
    "system",
    "Lock, sleep, shut down or restart the laptop. Everything except lock asks the user to confirm.",
    SystemArgs,
    risk=lambda args: "safe" if args.action == "lock" else "confirm",
)
def system(ctx: Context, args: SystemArgs) -> None:
    ctx.backend.system_action(args.action)
