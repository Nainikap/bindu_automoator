"""Apps approved once join the list; guesses always ask."""

import json

import pytest

from bindu.abilities.backend import DryRunBackend
from bindu.abilities.installed import InstalledApps, learnable
from bindu.app import Brain
from bindu.config import Config, load_learned
from bindu.ui.confirm import describe

APPS = {"Spotify": "spot-id", "Windows PowerShell": "ps-id", "Notepad": "np-id", "Claude": "claude!App", "Mail": "m"}


class FakeLLM:
    def __init__(self, answer=None):
        self.answer = answer

    def loaded(self):
        return True

    def chat(self, messages, schema):
        return json.dumps(self.answer)

    def warm_up(self, prompt):
        pass


@pytest.fixture
def make(tmp_path):
    def _make(reply=True, answer=None):
        asked = []
        cfg = Config()
        cfg.executor.step_delay_ms = 0
        brain = Brain(cfg, DryRunBackend(), lambda p: asked.append(p) or reply,
                      installed=InstalledApps(lambda: dict(APPS)), learned_path=tmp_path / "learned_apps.yaml")
        brain.planner.client = FakeLLM(answer)
        return brain, asked

    return _make


def test_asks_once_then_remembers_even_after_restart(make):
    brain, asked = make()
    assert brain.handle("open spotify").status == "done" and len(asked) == 1
    assert brain.handle("open spotify").status == "done" and len(asked) == 1
    assert "spotify" in brain.planner.system_prompt

    brain, asked = make()
    assert brain.handle("open spotify").status == "done" and asked == []
    assert brain.handle("close spotify").status == "done" and asked == []


def test_a_no_is_not_remembered(make, tmp_path):
    for reply in (False, None):
        brain, asked = make(reply)
        assert brain.handle("open spotify").status == "cancelled"
        assert "spotify" not in brain.ctx.apps
    assert not (tmp_path / "learned_apps.yaml").exists()


def test_command_shells_always_ask(make):
    brain, asked = make()
    brain.handle("open powershell")
    brain.handle("open powershell")
    assert len(asked) == 2
    assert not any(map(learnable, ("Command Prompt", "Terminal", "Git Bash", "Registry Editor", "Run", "WSL")))
    assert all(map(learnable, ("Spotify", "Visual Studio Code", "ChatGPT", "WhatsApp")))


def test_misheard_name_asks_every_time(make):
    brain, asked = make()
    brain.handle("open northpad")
    brain.handle("open northpad")
    assert len(asked) == 2


def test_llm_guess_asks_but_a_name_you_said_does_not(make):
    plan = {"steps": [{"open_app": {"name": "notepad"}}]}
    brain, asked = make(answer=plan)
    brain.handle("kindly bring up notepad now")
    assert asked == []
    brain.handle("kindly bring up northpad now")
    assert len(asked) == 1


def test_damaged_file_is_ignored(tmp_path):
    f = tmp_path / "learned_apps.yaml"
    for text in ("spotify: 3", "[1, 2]", "a: {b"):
        f.write_text(text)
        assert load_learned(f) == {}


def test_close_unlisted_app_targets_it_and_never_the_active_window(make):
    brain, asked = make()
    brain.ctx.backend.windows = {"Claude": 77}
    rec = brain.handle("Close, Claude,")
    assert rec.route == "fast" and rec.status == "done" and rec.confirmed is True
    assert describe(asked[0]).startswith("close Claude?")
    assert brain.ctx.backend.calls[-1] == ("window_action", ("close", 77))
    assert brain.handle("close claude").status == "done" and len(asked) == 1  # remembered

    brain, asked = make()
    brain.ctx.backend.windows = {"Claude": 0}
    assert brain.handle("close claude").status == "failed"
    assert not [c for c in brain.ctx.backend.calls if c[0] == "window_action"]


@pytest.mark.parametrize("step", [
    {"window": {"action": "close"}}, {"window": {"action": "minimize"}}, {"press_keys": {"keys": ["alt", "f4"]}}])
def test_plan_that_lost_the_app_name_is_refused(make, step):
    brain, asked = make(answer={"steps": [step]})
    rec = brain.handle("kindly close photoshop")
    assert rec.status == "rejected" and asked == [] and brain.ctx.backend.calls == []
    assert brain.handle("kindly do that to this window").status == "done"


def test_llm_may_name_an_unlisted_app(make):
    brain, asked = make(answer={"steps": [{"window": {"action": "close", "app": "claude"}}]})
    brain.ctx.backend.windows = {"Claude": 77}
    assert brain.handle("kindly close claude for me").status == "done" and len(asked) == 1
    assert brain.ctx.backend.calls[-1] == ("window_action", ("close", 77))


def test_close_website_does_not_pick_a_similar_app(make):
    brain, asked = make(answer={"steps": [{"window": {"action": "close", "app": "gmail"}}]})
    assert brain.handle("close gmail").status == "rejected" and asked == []
