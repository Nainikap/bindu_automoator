"""`@ability` decorator, parameter schemas and risk levels.

Each ability is a Python function plus a description (name, description,
risk = safe | confirm | blocked, JSON-schema parameters). The description is
what the LLM reads.

Phase 1.
"""

from __future__ import annotations
