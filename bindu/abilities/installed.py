"""`open_installed_app`: open any app Windows has in its Start menu, after asking.

apps.yaml is the short list that opens without a question. Anything else is
looked up here by name and waits for confirmation, which also covers near
misses ("northpad" -> Notepad): you see the real name before it opens. Once
approved, an app joins the short list (see `learnable` and Brain._learn).
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
import time
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field

from bindu.abilities.apps import launch
from bindu.abilities.registry import ArgsError, Context, ability
from bindu.names import match

log = logging.getLogger(__name__)

REFRESH_S = 60  # after a miss, look for newly installed apps at most this often

# Start menu entries that are not apps: uninstallers, web links and documents.
_NOT_APPS = re.compile(
    r"^uninstall\b|\b(?:manuals?|module docs|documentation|release notes|help|web ?site|faqs?)\b", re.IGNORECASE)
_NOT_APP_IDS = re.compile(r"^(?:https?|file):|\.(?:url|html?|chm|pdf|txt)$", re.IGNORECASE)


def start_menu_apps() -> dict[str, str]:
    """App name -> AppUserModelID, from Windows itself. Takes a few seconds."""
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
              "ConvertTo-Json -Compress @(Get-StartApps | Select-Object Name,AppID)")
    out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, check=True, timeout=60,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return {e["Name"]: e["AppID"] for e in json.loads(out.decode("utf-8-sig"))
            if not _NOT_APPS.search(e["Name"]) and not _NOT_APP_IDS.search(e["AppID"])}


# Apps that can run any command are never remembered: with type_text, a misheard
# sentence could do real damage, so opening one always asks.
_ALWAYS_ASK = re.compile(
    r"prompt|powershell|terminal|bash|\bcmd\b|\bcli\b|shell|\bwsl\b|registry|\brun\b|python|node\.js|\bidle\b",
    re.IGNORECASE)


def learnable(name: str) -> bool:
    return not _ALWAYS_ASK.search(name)


def app_target(app_id: str) -> str:
    return f"shell:AppsFolder\\{app_id}"


class InstalledApps:
    """The Start menu list, loaded once and refreshed in the background after a miss."""

    def __init__(self, loader: Callable[[], dict[str, str]] = dict):
        self._loader = loader
        self._apps: dict[str, str] | None = None
        self._loaded_at = 0.0
        self._lock = threading.Lock()

    def load(self, force: bool = False) -> dict[str, str]:
        with self._lock:
            if self._apps is None or force:
                try:
                    self._apps = self._loader()
                    log.info("%d installed apps found", len(self._apps))
                except (OSError, subprocess.SubprocessError, ValueError) as e:
                    log.warning("could not list installed apps: %s", e)
                    self._apps = self._apps or {}
                self._loaded_at = time.monotonic()
            return self._apps

    def find(self, query: str) -> str | None:
        name = match(query, list(self.load()))
        if name is None and time.monotonic() - self._loaded_at > REFRESH_S:
            self._loaded_at = time.monotonic()
            threading.Thread(target=self.load, args=(True,), daemon=True).start()
        return name

    def app_id(self, name: str) -> str | None:
        return self.load().get(name)

    def vocabulary(self, limit: int = 60) -> list[str]:
        """One-word names, to help speech-to-text spell them."""
        return [n for n in self.load() if re.fullmatch(r"[^\W\d_]{4,}", n)][:limit]


class OpenInstalledAppArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60, description="App name.")


def _resolve(ctx: Context, args: OpenInstalledAppArgs) -> OpenInstalledAppArgs:
    name = ctx.installed.find(args.name) if ctx.installed else None
    if name is None:
        raise ArgsError([f"no installed app is called '{args.name}'"], retry=False)
    return OpenInstalledAppArgs(name=name)


@ability(
    "open_installed_app",
    "Open any other app installed on this computer, by name. Asks the user to confirm.",
    OpenInstalledAppArgs,
    risk="confirm",
    resolve=_resolve,
)
def open_installed_app(ctx: Context, args: OpenInstalledAppArgs) -> str:
    return launch(ctx, args.name, app_target(ctx.installed.app_id(args.name)), args.name)
