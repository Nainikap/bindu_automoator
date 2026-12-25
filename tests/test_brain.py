"""Whole text -> plan -> action flow with a fake LLM and the dry-run backend."""

import json

import pytest

from bindu.abilities.backend import DryRunBackend
from bindu.app import Brain
from bindu.brain.llm_client import LLMError
from bindu.config import Config
from bindu.log import CommandLog


class FakeLLM:
    def __init__(self, answer=None, error=None):
        self.answer, self.error = answer, error

    def loaded(self):
        return True

    def chat(self, messages, schema):
        if self.error:
            raise self.error
        return json.dumps(self.answer)


@pytest.fixture
def make(tmp_path):
    def _make(answer=None, error=None, confirmer=None):
        backend = DryRunBackend()
        cfg = Config()
        cfg.executor.step_delay_ms = 0
        brain = Brain(cfg, backend, confirmer, CommandLog(tmp_path))
        brain.planner.client = FakeLLM(answer, error)
        return brain, backend

    return _make


def test_fast_path_skips_llm(make):
    brain, backend = make(error=AssertionError("LLM must not be called"))
    rec = brain.handle("Jarvis, volume up.")
    assert rec.route == "fast" and rec.status == "done"
    assert backend.calls == [("set_volume", (60,))]


def test_llm_path(make, tmp_path):
    plan = {"steps": [{"ability": "open_app", "args": {"name": "notepad"}},
                      {"ability": "type_text", "args": {"text": "hello"}}], "reason": ""}
    brain, backend = make(plan)
    rec = brain.handle("open notepad and compose a poem")
    assert rec.route == "llm" and rec.status == "done"
    assert ("type_text", ("hello",)) in backend.calls
    assert "llm" in rec.timing_ms and "exec" in rec.timing_ms
    logged = [json.loads(l) for f in tmp_path.glob("*.jsonl") for l in f.read_text().splitlines()]
    assert logged[-1]["status"] == "done" and logged[-1]["heard"] == "open notepad and compose a poem"


def test_not_understood(make):
    brain, backend = make({"steps": [], "reason": "cannot order food"})
    rec = brain.handle("order a pizza")
    assert rec.status == "not_understood" and backend.calls == []


def test_llm_down_fails_cleanly(make):
    brain, _ = make(error=LLMError("cannot reach Ollama"))
    rec = brain.handle("open notepad and compose a poem")
    assert rec.status == "failed" and "Ollama" in rec.error


def test_risky_needs_confirmation(make):
    brain, backend = make({"steps": [{"ability": "system", "args": {"action": "shutdown"}}], "reason": ""},
                          confirmer=lambda p: False)
    rec = brain.handle("shut down the laptop")
    assert rec.status == "cancelled" and rec.confirmed is False and backend.calls == []


def test_earlier_stop_does_not_cancel_next_command(make):
    brain, backend = make()
    assert brain.handle("stop").status == "cancelled"
    assert brain.handle("mute").status == "done"
