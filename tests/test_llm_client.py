"""Ollama client against a fake HTTP server (no model needed)."""

import json

import httpx
import pytest

from bindu.brain.llm_client import LLMError, OllamaClient
from bindu.config import LlmConfig


def client(handler):
    return OllamaClient(LlmConfig(), transport=httpx.MockTransport(handler))


def test_chat_sends_schema_and_returns_content():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": '<think>hmm</think>{"steps": [], "reason": "x"}'}})

    out = client(handler).chat([{"role": "user", "content": "hi"}], {"type": "object"})
    assert out == '{"steps": [], "reason": "x"}'
    assert seen["format"] == {"type": "object"}
    assert seen["options"]["temperature"] == 0
    assert seen["stream"] is False and seen["think"] is False
    assert seen["model"] == "qwen3.5:4b" and seen["keep_alive"] == "10m"


def test_missing_model():
    with pytest.raises(LLMError, match="ollama pull"):
        client(lambda r: httpx.Response(404, json={"error": "model not found"})).chat([], {})


def test_ollama_down():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(LLMError, match="cannot reach"):
        client(handler).chat([], {})


def test_check_model_pulled():
    tags = {"models": [{"name": "qwen3.5:4b"}, {"name": "llama3.2:latest"}]}
    client(lambda r: httpx.Response(200, json=tags)).check()
    with pytest.raises(LLMError, match="not pulled"):
        client(lambda r: httpx.Response(200, json={"models": []})).check()


def test_warm_up_ends_where_the_users_words_begin():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content), path=request.url.path)
        return httpx.Response(200, json={})

    client(handler).warm_up("RULES")
    assert seen["path"] == "/api/generate" and seen["raw"] is True
    assert seen["prompt"] == "<|im_start|>system\nRULES<|im_end|>\n<|im_start|>user\n"


@pytest.mark.parametrize("cached, missed", [(570, False), (79, True), (None, False)])
def test_notices_a_lost_cache(cached, missed):
    body = {"message": {"content": "{}"}, "prompt_eval_count": 582, "prompt_eval_cached_count": cached}
    c = client(lambda r: httpx.Response(200, json=body))
    c.chat([], {})
    assert c.cache_missed is missed
