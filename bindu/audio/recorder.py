"""Records the spoken command after a wake-up or during push-to-talk.

webrtcvad decides which 20 ms pieces contain speech. Recording stops after
`silence_ms` of silence following speech, at `max_record_s`, or when nobody
starts speaking within `no_speech_s`. Sound that ends within `lead_in_ms` (the
tail of the wake word, the beep) does not start the silence countdown, so there
is time to begin the command; it is kept in the recording in case it was a very
quick command. In push-to-talk mode only the key
release (or the hard limit) stops it.
"""

from __future__ import annotations

from typing import Callable

import numpy as np

from bindu.audio.mic import FRAME_MS, SAMPLE_RATE

SUB_MS = 20
SUB_SAMPLES = SAMPLE_RATE * SUB_MS // 1000  # 320


def webrtc_vad(aggressiveness: int = 2) -> Callable[[np.ndarray], bool]:
    import webrtcvad

    vad = webrtcvad.Vad(aggressiveness)

    def is_speech(frame: np.ndarray) -> bool:
        pieces = [frame[i : i + SUB_SAMPLES] for i in range(0, len(frame) - SUB_SAMPLES + 1, SUB_SAMPLES)]
        voiced = sum(vad.is_speech(p.tobytes(), SAMPLE_RATE) for p in pieces)
        return voiced * 2 >= len(pieces)  # at least half of the 20 ms pieces

    return is_speech


class Recorder:
    def __init__(
        self,
        silence_ms: int = 700,
        max_record_s: float = 8,
        is_speech: Callable[[np.ndarray], bool] | None = None,
        no_speech_s: float = 4.0,
        min_speech_ms: int = 160,
        lead_in_ms: int = 0,
    ):
        self.silence_ms = silence_ms
        self.max_ms = int(max_record_s * 1000)
        self.no_speech_ms = int(no_speech_s * 1000)
        self.min_speech_ms = min_speech_ms
        self.lead_in_ms = lead_in_ms
        self.is_speech = is_speech or webrtc_vad()
        self.reset()

    def reset(self, hold: bool = False) -> None:
        self.hold = hold
        self.frames: list[np.ndarray] = []
        self.elapsed_ms = 0
        self.speech_ms = 0
        self.quiet_ms = 0
        self.done = False
        self.stop_reason = ""

    start = reset

    def feed(self, frame: np.ndarray) -> bool:
        """Add one 80 ms frame. Returns True when the recording is finished."""
        if self.done:
            return True
        self.frames.append(frame)
        self.elapsed_ms += FRAME_MS
        if self.is_speech(frame):
            self.speech_ms += FRAME_MS
            self.quiet_ms = 0
        else:
            self.quiet_ms += FRAME_MS

        if self.elapsed_ms >= self.max_ms:
            self._finish("max_length")
        elif not self.hold:
            speech_end_ms = self.elapsed_ms - self.quiet_ms
            started = self.speech_ms >= self.min_speech_ms and speech_end_ms > self.lead_in_ms
            if started and self.quiet_ms >= self.silence_ms:
                self._finish("silence")
            elif not started and self.elapsed_ms >= self.no_speech_ms:
                self._finish("no_speech")
        return self.done

    def release(self) -> None:
        """Push-to-talk key released."""
        self._finish("released")

    def _finish(self, reason: str) -> None:
        self.done = True
        self.stop_reason = reason

    @property
    def has_speech(self) -> bool:
        return self.speech_ms >= self.min_speech_ms

    def audio(self) -> np.ndarray:
        """The recording as int16, with trailing silence trimmed (keeps 200 ms)."""
        if not self.frames:
            return np.zeros(0, dtype=np.int16)
        audio = np.concatenate(self.frames)
        if not self.hold and self.stop_reason == "silence":
            keep = max(0, self.quiet_ms - 200) * SAMPLE_RATE // 1000
            if keep:
                audio = audio[:-keep]
        return audio
