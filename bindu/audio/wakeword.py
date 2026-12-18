"""openWakeWord wrapper.

Scores every 80 ms frame. Above `threshold` it reports a wake-up, then
ignores the next `cooldown_s` so one "Jarvis" is not counted twice.

Models live in assets/models/openwakeword/ so the packaged app works offline.
`python -m bindu --download-models` fetches them once. A custom model (for
example a trained "bindu.onnx") can be put there and named in config.yaml.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

MODEL_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "models" / "openwakeword"
FEATURE_MODELS = ("melspectrogram.onnx", "embedding_model.onnx")


def _model_file(name: str) -> Path | None:
    """Find a wake-word model file: exact path, or by name in MODEL_DIR."""
    p = Path(name)
    if p.suffix == ".onnx" and p.exists():
        return p
    if MODEL_DIR.exists():
        for f in sorted(MODEL_DIR.glob(f"{p.stem}*.onnx")):
            return f
    return None


def download_models(names: list[str]) -> Path:
    """Fetch the shared feature models and the named wake-word models into MODEL_DIR."""
    from openwakeword import utils

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    utils.download_models(model_names=names, target_directory=str(MODEL_DIR))
    for extra in [*MODEL_DIR.glob("*.tflite"), MODEL_DIR / "silero_vad.onnx"]:  # not used by Bindu
        extra.unlink(missing_ok=True)
    return MODEL_DIR


class WakeWord:
    def __init__(self, model: str = "hey_jarvis", threshold: float = 0.5, cooldown_s: float = 2.0):
        self.model_name = model
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self._model = None
        self._quiet_until = 0.0
        self.last_score = 0.0

    def load(self) -> None:
        if self._model is not None:
            return
        from openwakeword.model import Model

        path = _model_file(self.model_name)
        mel, emb = (MODEL_DIR / f for f in FEATURE_MODELS)
        if path is None or not mel.exists() or not emb.exists():
            raise FileNotFoundError(
                f"wake-word model '{self.model_name}' not found in {MODEL_DIR}; "
                "run: python -m bindu --download-models"
            )
        self._model = Model(
            wakeword_models=[str(path)],
            inference_framework="onnx",
            melspec_model_path=str(mel),
            embedding_model_path=str(emb),
        )
        log.info("wake word model loaded: %s", path.name)

    def score(self, frame: np.ndarray) -> float:
        self.load()
        preds = self._model.predict(frame)
        self.last_score = float(max(preds.values())) if preds else 0.0
        return self.last_score

    def detect(self, frame: np.ndarray) -> bool:
        score = self.score(frame)
        now = time.monotonic()
        if now < self._quiet_until or score < self.threshold:
            return False
        self._quiet_until = now + self.cooldown_s
        self.reset()
        return True

    def reset(self) -> None:
        if self._model is not None:
            self._model.reset()
