"""What keeps Bindu running all day: the LLM on demand, and a microphone that comes back."""

import json
import threading

import httpx
import pytest

from bindu.abilities.backend import DryRunBackend
from bindu.app import Brain, VoiceApp
from bindu.audio.mic import Mic
from bindu.brain.llm_client import LLMError, OllamaClient
from bindu.config import Config, LlmConfig
from bindu.events import EventType, subscribe, unsubscribe


class FakeLLM:
    def __init__(self, loaded, fails=False):
        self.is_loaded, self.fails, self.calls = loaded, fails, []

    def loaded(self):
        return self.is_loaded

    def warm_up(self, prompt):
        self.calls.append("warm_up")
        if self.fails:
            raise LLMError("no Ollama")

    def chat(self, messages, schema):
        self.calls.append("chat")
        return json.dumps({"steps": [{"open_app": {"name": "notepad"}}]})


@pytest.fixture
def run():
    details = []

    def seen(event):
        if event.type == EventType.STATE and event.data.get("detail"):
            details.append(event.data["detail"])

    subscribe(seen)

    def _run(llm, text="please get notepad going for me"):
        cfg = Config()
        cfg.executor.step_delay_ms = 0
        brain = Brain(cfg, DryRunBackend())
        brain.planner.client = llm
        return brain.handle(text), details

    yield _run
    unsubscribe(seen)


def test_the_model_is_loaded_before_the_first_llm_command(run):
    llm = FakeLLM(loaded=False)
    rec, details = run(llm)
    assert rec.status == "done" and llm.calls == ["warm_up", "chat"] and details


def test_a_loaded_model_answers_directly(run):
    llm = FakeLLM(loaded=True)
    rec, details = run(llm)
    assert rec.status == "done" and llm.calls == ["chat"] and not details


def test_simple_commands_never_load_the_model(run):
    llm = FakeLLM(loaded=False)
    rec, _ = run(llm, "next page")
    assert rec.status == "done" and llm.calls == []


def test_a_model_that_cannot_load_fails_the_command(run):
    rec, _ = run(FakeLLM(loaded=False, fails=True))
    assert rec.status == "failed" and "Ollama" in rec.error


@pytest.mark.parametrize("names,expected", [(["qwen3.5:4b"], True), (["other:1b"], False), ([], False)])
def test_loaded_asks_ollama(names, expected):
    def handler(request):
        assert request.url.path == "/api/ps"
        return httpx.Response(200, json={"models": [{"name": n, "model": n} for n in names]})

    client = OllamaClient(LlmConfig(model="qwen3.5:4b"), httpx.MockTransport(handler))
    assert client.loaded() is expected


class FakeMic(Mic):
    def __init__(self, fail_times):
        super().__init__()
        self.fail_times, self.tries = fail_times, 0

    def silent_for(self):
        return 99

    def reopen(self):
        self.tries += 1
        if self.tries <= self.fail_times:
            raise OSError("no device")


class FakeTray:
    def __init__(self):
        self.errors = []

    def set_error(self, message):
        self.errors.append(message)


def test_a_lost_microphone_is_reopened():
    app = VoiceApp.__new__(VoiceApp)
    app.mic, app.tray, app._mic_lost = FakeMic(fail_times=2), FakeTray(), False
    app.wake = type("Wake", (), {"reset": lambda self: None})()
    app.running, app.paused, app._ptt = threading.Event(), False, threading.Event()
    for _ in range(3):
        app._reopen_mic()
    assert app.tray.errors == ["no microphone", None] and not app._mic_lost
