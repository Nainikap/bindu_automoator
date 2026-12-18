"""Builds the system prompt from the ability registry.

Only abilities whose risk is not `blocked` are described to the LLM.

Phase 3.
"""

from __future__ import annotations
