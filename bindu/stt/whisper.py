"""faster-whisper wrapper.

Loads `stt.model` (int8, CPU) once and turns an utterance into a `transcript`
event, e.g. "open notepad and type milk eggs bread".

Phase 4.
"""

from __future__ import annotations
