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


class Loop:
    """A VoiceApp with fake parts: wakes on the first frame, records until `done`."""

    def __init__(self, transcribing=lambda: None):
        import queue

        import numpy as np

        self.app = app = VoiceApp.__new__(VoiceApp)
        self.done, self.handled, self.stopped = threading.Event(), [], []
        woke = iter([True])
        frame = np.zeros(1280, np.int16)
        app.mic = type("M", (), {"read": lambda s, t: threading.Event().wait(0.002) or frame})()
        app.wake = type("W", (), {"last_score": 1.0, "reset": lambda s: None,
                                  "detect": lambda s, f: next(woke, False)})()
        app.recorder = type("R", (), {"hold": False, "has_speech": True, "start": lambda s, hold: None,
                                      "feed": lambda s, f: self.done.is_set(), "audio": lambda s: frame})()
        app.stt = type("S", (), {"last_ms": 1, "transcribe": lambda s, a: transcribing() or "next page"})()
        app.brain = type("B", (), {"busy": False, "stop": lambda s: self.stopped.append(1),
                                   "router": type("Rt", (), {"route": lambda s, t: type("K", (), {"kind": "x"})})()})()
        app.hub = type("H", (), {"answer": lambda s, v: self.stopped.append(v)})()
        app._run_command = lambda text, timing: self.handled.append(text)
        app.overlay = app.tray = None
        app.paused, app._recording_no, app.utterances = False, 0, queue.Queue()
        app.running, app._ptt, app._ptt_released, app._drop_recording = (threading.Event() for _ in range(4))
        app.running.set()
        self.threads = [threading.Thread(target=t, daemon=True) for t in (app._audio_loop, app._speech_loop)]
        for t in self.threads:
            t.start()

    def finish(self):
        threading.Event().wait(0.15)
        self.app.running.clear()
        for t in self.threads:
            t.join(2)
        return self.handled


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    from bindu.ui import sounds

    monkeypatch.setattr(sounds, "enabled", False)


def test_a_recording_becomes_a_command():
    loop = Loop()
    threading.Event().wait(0.05)
    loop.done.set()
    assert loop.finish() == ["next page"]


def test_x_while_listening_throws_the_recording_away():
    loop = Loop()
    threading.Event().wait(0.05)
    loop.app.dismiss("listen")
    loop.done.set()
    assert loop.finish() == [] and loop.stopped == []


def test_x_while_transcribing_throws_the_words_away():
    entered, go = threading.Event(), threading.Event()
    loop = Loop(transcribing=lambda: entered.set() or go.wait(2) and None)
    loop.done.set()
    assert entered.wait(2)
    loop.app.dismiss("hear")
    go.set()
    assert loop.finish() == []


def test_x_on_a_command_stops_it_and_answers_no():
    loop = Loop()
    loop.app.dismiss("work")
    assert loop.stopped == [1, False]
    loop.finish()
