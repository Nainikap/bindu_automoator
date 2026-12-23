"""Finding installed apps by spoken name, and opening them only after a yes."""

import json

import pytest

from bindu.abilities.installed import _NOT_APP_IDS, _NOT_APPS, InstalledApps, match
from bindu.brain.planner import Planner, validate
from bindu.executor import Executor
from bindu.ui.confirm import describe

NAMES = ["Visual Studio 2022", "Visual Studio Code", "Visual Studio Installer", "Spotify", "ChatGPT", "Claude",
         "Notepad", "Blender 4.4", "Microsoft Teams", "Sticky Notes", "Sticky Notes (new)", "Unity", "Unity Hub",
         "Zoom Workplace", "WhatsApp", "Paint", "Settings", "Task Manager", "Run", "R 4.5.2"]


@pytest.mark.parametrize("said, name", [
    ("spotify", "Spotify"), ("chat gpt", "ChatGPT"), ("charge gpt", "ChatGPT"), ("northpad", "Notepad"),
    ("vs code", "Visual Studio Code"), ("visual studio", "Visual Studio 2022"), ("blender", "Blender 4.4"),
    ("teams", "Microsoft Teams"), ("zoom", "Zoom Workplace"), ("unity", "Unity"), ("unity hub", "Unity Hub"),
    ("whats app", "WhatsApp"), ("sticky notes", "Sticky Notes"),
    ("a new tab", None), ("the door", None), ("photoshop", None), ("r", None), ("...", None),
])
def test_match(said, name):
    assert match(said, NAMES) == name


def test_uninstallers_and_documents_are_left_out():
    assert _NOT_APPS.search("Uninstall Node.js") and _NOT_APPS.search("Python 3.12 Manuals (64-bit)")
    assert _NOT_APP_IDS.search("https://nodejs.org/") and _NOT_APP_IDS.search(r"{7C5A}\Fityk\fityk.url")
    assert not _NOT_APPS.search("Spotify") and not _NOT_APP_IDS.search(r"C:\Spotify\Spotify.exe")


@pytest.fixture
def ctx_apps(ctx):
    ctx.installed = InstalledApps(lambda: {"Spotify": "spotify-id"})
    return ctx


def test_opens_only_after_yes(ctx_apps, backend):
    p = validate({"steps": [{"open_installed_app": {"name": "spotify"}}]}, ctx_apps)
    assert describe(p).startswith("open Spotify?")
    for answer in (False, None):
        assert Executor(ctx_apps, 0, confirmer=lambda _p: answer).run(p).status == "cancelled"
    assert backend.calls == []
    assert Executor(ctx_apps, 0, confirmer=lambda _p: True).run(p).status == "done"
    assert backend.calls[0] == ("start_app", ("shell:AppsFolder\\spotify-id",))


def test_missing_app_does_not_ask_the_llm_twice(ctx_apps):
    class Client:
        calls = 0

        def chat(self, messages, schema):
            self.calls += 1
            return json.dumps({"steps": [{"open_installed_app": {"name": "photoshop"}}]})

    client = Client()
    out = Planner(client, ctx_apps).plan("open photoshop")
    assert out.status == "rejected" and client.calls == 1 and "photoshop" in out.problems[0]


def test_failed_listing_is_not_fatal():
    def broken():
        raise OSError("no powershell")

    assert InstalledApps(broken).find("spotify") is None
