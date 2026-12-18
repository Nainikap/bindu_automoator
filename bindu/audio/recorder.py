"""Records the spoken command after a wake-up or push-to-talk.

Uses Silero VAD (or webrtcvad) to stop after `audio.silence_ms` of silence,
with a hard limit of `audio.max_record_s`. Emits an `utterance` event.

Phase 4.
"""

from __future__ import annotations
