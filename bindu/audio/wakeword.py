"""openWakeWord / Porcupine wrapper.

Scores each audio frame; above `wake_word.threshold` it emits a `wake` event
and plays the start beep.

Phase 5.
"""

from __future__ import annotations
