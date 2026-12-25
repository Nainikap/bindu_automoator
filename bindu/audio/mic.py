"""Microphone stream and ring buffer.

Reads 80 ms frames (16 kHz, mono, int16) with `sounddevice` into a queue for
the audio loop, and keeps the last 2 seconds in a ring buffer. Nothing is
written to disk.
"""

from __future__ import annotations

import logging
import queue
import time
from collections import deque

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
FRAME_SAMPLES = 1_280  # 80 ms: what openWakeWord expects
FRAME_MS = FRAME_SAMPLES * 1000 // SAMPLE_RATE
RING_FRAMES = 2_000 // FRAME_MS  # last 2 seconds


class Mic:
    def __init__(self, device: str | int = "default"):
        self.device = None if device in ("default", "", None) else device
        self.frames: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=250)  # ~20 s
        self.ring: deque[np.ndarray] = deque(maxlen=RING_FRAMES)
        self.dropped = 0
        self._stream = None
        self._last_frame = 0.0

    def start(self) -> None:
        import sounddevice as sd

        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=FRAME_SAMPLES,
            device=self.device,
            callback=self._callback,
        )
        self._stream.start()
        self._last_frame = time.monotonic()
        log.info("microphone open: %s", self.device_name())

    def _callback(self, indata, _frames, _time, status) -> None:
        if status:
            log.debug("mic status: %s", status)
        self._last_frame = time.monotonic()
        frame = indata[:, 0].copy()
        self.ring.append(frame)
        try:
            self.frames.put_nowait(frame)
        except queue.Full:  # the consumer is stuck; never block the audio thread
            self.dropped += 1

    def read(self, timeout: float = 0.5) -> np.ndarray | None:
        try:
            return self.frames.get(timeout=timeout)
        except queue.Empty:
            return None

    def silent_for(self) -> float:
        """Seconds since the microphone last delivered anything (even silence)."""
        return time.monotonic() - self._last_frame

    def reopen(self) -> None:
        """Open the microphone again after sleep, or after it was unplugged."""
        import sounddevice as sd

        self._last_frame = time.monotonic()  # so a failed try waits before the next one
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except Exception:
                log.debug("closing the old microphone stream failed", exc_info=True)
        sd._terminate()  # PortAudio lists the devices only once, when it starts
        sd._initialize()
        self.clear()
        self.start()

    def clear(self) -> None:
        while not self.frames.empty():
            try:
                self.frames.get_nowait()
            except queue.Empty:
                break

    def device_name(self) -> str:
        import sounddevice as sd

        try:
            info = sd.query_devices(self.device, kind="input")
            return str(info["name"])
        except Exception:
            return str(self.device or "default")

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def __enter__(self) -> "Mic":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()


def level(frame: np.ndarray) -> float:
    """Loudness of a frame, 0..1 (RMS of int16 samples)."""
    if frame.size == 0:
        return 0.0
    rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
    return min(1.0, rms / 10_000)
