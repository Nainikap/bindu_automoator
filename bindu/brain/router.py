"""Fast path vs LLM path.

If the transcript exactly matches a phrase in `commands.yaml` it becomes a
one-step plan immediately; otherwise it goes to the LLM planner.

Phase 2.
"""

from __future__ import annotations
