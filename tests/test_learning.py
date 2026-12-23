"""Apps approved once join the list; guesses always ask."""

import json

import pytest

from bindu.abilities.backend import DryRunBackend
from bindu.abilities.installed import InstalledApps, learnable
from bindu.app import Brain
from bindu.config import Config, load_learned

APPS = {"Spotify": "spot-id", "Windows PowerShell": "ps-id", "Notepad": "np-id"}


class FakeLLM:
    def __init__(self, answer=None):
        self.answer = answer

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
