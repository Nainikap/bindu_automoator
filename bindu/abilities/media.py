"""`media` keys and `set_volume` (via pycaw)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bindu.abilities.registry import Context, ability


class MediaArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["play_pause", "next", "previous", "mute"]


@ability("media", "Media keys: play or pause, next or previous track, mute or unmute.", MediaArgs)
def media(ctx: Context, args: MediaArgs) -> None:
    ctx.backend.media_key(args.action)


class SetVolumeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: int | None = Field(None, ge=0, le=100, description="Absolute volume 0-100.")
    change: int | None = Field(None, ge=-50, le=50, description="Relative change, -50 to +50.")

    @model_validator(mode="after")
    def exactly_one(self) -> "SetVolumeArgs":
        if (self.level is None) == (self.change is None):
            raise ValueError("give exactly one of level or change")
        return self


@ability(
    "set_volume",
    "Set the speaker volume to a level, or change it up or down. Use only one of level or change.",
    SetVolumeArgs,
)
def set_volume(ctx: Context, args: SetVolumeArgs) -> str:
    if args.level is not None:
        level = args.level
    else:
        level = max(0, min(100, ctx.backend.get_volume() + args.change))
    ctx.backend.set_volume(level)
    return f"volume {level}"
