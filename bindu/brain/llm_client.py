"""Ollama `/api/chat` client (local only, 127.0.0.1).

Uses structured output: the plan JSON schema goes in `format`, so the model
must answer in that shape. `keep_alive` keeps the model loaded between
commands and `temperature: 0` makes plans repeatable.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from bindu.config import LlmConfig

log = logging.getLogger(__name__)


class LLMError(Exception):
    """Ollama is not running, the model is missing, or the call timed out."""


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class OllamaClient:
    def __init__(self, cfg: LlmConfig, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self.http = httpx.Client(
            base_url=cfg.host.rstrip("/"),
            timeout=httpx.Timeout(cfg.timeout_s, connect=3.0),
            transport=transport,
        )
        self.cache_missed = False  # the last chat had to re-read the whole prompt

    def _post(self, path: str, payload: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        try:
            r = self.http.post(path, json=payload, timeout=timeout or httpx.USE_CLIENT_DEFAULT)
        except httpx.TimeoutException as e:
            raise LLMError(
                f"Ollama did not answer within {timeout or self.cfg.timeout_s:.0f} s "
                "(is it reloading the model? see `ollama ps`)"
            ) from e
        except httpx.HTTPError as e:
            raise LLMError(f"cannot reach Ollama at {self.cfg.host}: {e}") from e
        if r.status_code == 404:
            raise LLMError(f"model '{self.cfg.model}' not found: run `ollama pull {self.cfg.model}`")
        if r.status_code >= 400:
            raise LLMError(f"Ollama error {r.status_code}: {r.text[:200]}")
        return r.json()

    def _options(self, **opts: Any) -> dict[str, Any]:
        if self.cfg.num_ctx:
            opts["num_ctx"] = self.cfg.num_ctx
        return opts

    def chat(self, messages: list[dict[str, str]], schema: dict[str, Any], timeout: float | None = None) -> str:
        payload = {
            "model": self.cfg.model,
            "stream": False,
            "keep_alive": self.cfg.keep_alive,
            "think": self.cfg.think,
            # presence_penalty 0: some models ship 1.5, which punishes the repeated JSON keys
            "options": self._options(temperature=0, top_k=1, presence_penalty=0),
            "format": schema,
            "messages": messages,
        }
        data = self._post("/api/chat", payload, timeout)
        read, cached = data.get("prompt_eval_count"), data.get("prompt_eval_cached_count")
        self.cache_missed = bool(read) and cached is not None and cached < read / 2
        log.debug("llm: %s prompt tokens (%s cached), %s written, %.1f s", read, cached,
                  data.get("eval_count"), data.get("total_duration", 0) / 1e9)
        content = data.get("message", {}).get("content", "")
        return _THINK.sub("", content).strip()

    def models(self) -> list[str]:
        try:
            r = self.http.get("/api/tags", timeout=3.0)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"cannot reach Ollama at {self.cfg.host}: {e}") from e
        return [m.get("name", "") for m in r.json().get("models", [])]

    def loaded(self) -> bool:
        """Is the model in memory now?"""
        try:
            r = self.http.get("/api/ps", timeout=3.0)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"cannot reach Ollama at {self.cfg.host}: {e}") from e
        return any(self.cfg.model in (m.get("name"), m.get("model")) for m in r.json().get("models", []))

    def check(self) -> None:
        """Raise LLMError unless Ollama answers and the configured model is pulled."""
        names = self.models()
        wanted = self.cfg.model if ":" in self.cfg.model else f"{self.cfg.model}:latest"
        if wanted not in names and self.cfg.model not in names:
            raise LLMError(f"model '{self.cfg.model}' not pulled (have: {', '.join(names) or 'none'})")

    def warm_up(self, system_prompt: str | None = None) -> None:
        """Load the model, and read the system prompt once so Ollama caches it.

        Reading the prompt costs ~15 s on a laptop CPU. Qwen 3.5 can only resume
        from a snapshot, and Ollama takes those near the end of a request. So the
        first request ends exactly where the user's words will begin (Qwen's
        ChatML format): every later command resumes there and reads only its own
        words. Other models get a normal chat request.
        """
        if system_prompt and self.cfg.model.startswith("qwen"):
            self._post(
                "/api/generate",
                {
                    "model": self.cfg.model,
                    "stream": False,
                    "keep_alive": self.cfg.keep_alive,
                    "raw": True,
                    "prompt": f"<|im_start|>system\n{system_prompt}<|im_end|>\n<|im_start|>user\n",
                    "options": self._options(num_predict=1),
                },
                timeout=180.0,
            )
            return
        messages = [{"role": "user", "content": "hi"}]
        if system_prompt:
            messages.insert(0, {"role": "system", "content": system_prompt})
        self._post(
            "/api/chat",
            {
                "model": self.cfg.model,
                "stream": False,
                "keep_alive": self.cfg.keep_alive,
                "think": self.cfg.think,
                "options": self._options(num_predict=1),
                "messages": messages,
            },
            timeout=180.0,  # loading a 4B model from disk can take a while the first time
        )

    def close(self) -> None:
        self.http.close()
