"""Ollama `/api/chat` client.

POSTs to `{llm.host}/api/chat` with `stream: false`, `keep_alive: 60m`,
`temperature: 0` and the plan JSON schema in `format`. Times out after
`llm.timeout_s`. Also sends the start-up warm-up request.

Phase 3.
"""

from __future__ import annotations
