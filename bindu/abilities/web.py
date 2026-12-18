"""`open_url` (sites from sites.yaml) and `web_search` in the default browser."""

from __future__ import annotations

from typing import Literal
from urllib.parse import quote_plus

from pydantic import BaseModel, ConfigDict, Field

from bindu.abilities.registry import AbilityError, Context, ability


class OpenUrlArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site: str = Field(description="Website name.")


@ability(
    "open_url",
    "Open a known website in the default browser.",
    OpenUrlArgs,
    choices={"site": "sites"},
)
def open_url(ctx: Context, args: OpenUrlArgs) -> None:
    ctx.backend.open_url(ctx.sites[args.site])


class WebSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=200, description="What to search for.")
    engine: Literal["google", "youtube"] = "google"


@ability("web_search", "Search Google or YouTube in the default browser.", WebSearchArgs)
def web_search(ctx: Context, args: WebSearchArgs) -> None:
    template = ctx.search.get(args.engine)
    if not template:
        raise AbilityError(f"no search URL for {args.engine} in sites.yaml")
    ctx.backend.open_url(template.replace("{query}", quote_plus(args.query)))
