"""faster-whisper wrapper.

Loads the model once (int8 on the CPU) and turns a recording into text. The
initial prompt lists app and site names so Whisper spells them the way
Bindu's lists do.
"""

from __future__ import annotations

import logging
import re
import time

import numpy as np

log = logging.getLogger(__name__)

# What Whisper tends to "hear" in silence or noise.
HALLUCINATIONS = {
    "", "you", "thank you", "thanks for watching", "thank you for watching",
    "bye", "okay", "so", "uh", "um", "hmm",
}


class Transcriber:
    def __init__(self, model: str = "base.en", language: str = "en", vocabulary: list[str] | None = None,
                 cpu_threads: int = 0, download_root: str | None = None):
        self.model_name = model
        self.language = language
        self.cpu_threads = cpu_threads
        self.download_root = download_root
        self.set_vocabulary(vocabulary or [])
        self._model = None
        self.last_ms = 0

    def set_vocabulary(self, vocabulary: list[str]) -> None:
        words = ", ".join(vocabulary)
        self.prompt = f"Voice commands for a Windows laptop: {words}." if words else None

    def load(self) -> None:
        if self._model is None:
            from faster_whisper import WhisperModel

            t0 = time.perf_counter()
            kwargs = dict(device="cpu", compute_type="int8", cpu_threads=self.cpu_threads,
                          download_root=self.download_root)
            try:  # offline first: never touch the network when the model is already here
                self._model = WhisperModel(self.model_name, local_files_only=True, **kwargs)
            except Exception:
                log.info("whisper %s not found locally, downloading", self.model_name)
                self._model = WhisperModel(self.model_name, **kwargs)
            log.info("whisper %s loaded in %.1f s", self.model_name, time.perf_counter() - t0)

    def transcribe(self, audio: np.ndarray) -> str:
        """int16 or float32 mono 16 kHz audio -> text ('' if nothing useful was said)."""
        self.load()
        if audio.dtype == np.int16:
            audio = audio.astype(np.float32) / 32768.0
        if audio.size < 16_000 * 0.3:
            return ""
        t0 = time.perf_counter()
        segments, _info = self._model.transcribe(
            audio,
            language=self.language,
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
            without_timestamps=True,
            initial_prompt=self.prompt,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        self.last_ms = int((time.perf_counter() - t0) * 1000)
        if re.sub(r"[^\w\s]", "", text.lower()).strip() in HALLUCINATIONS:
            return ""
        return text
