"""Loads and checks the YAML config files.

The defaults ship in ``config/`` next to the code. A user copy in
``%LOCALAPPDATA%\\Bindu\\config`` overrides them, so a rebuild never overwrites
personal settings.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

log = logging.getLogger(__name__)

PACKAGE_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
USER_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Bindu"
USER_CONFIG_DIR = USER_DIR / "config"
LOG_DIR = USER_DIR / "logs"
LEARNED_APPS = USER_DIR / "learned_apps.yaml"  # apps you approved once


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WakeWordConfig(_Strict):
    engine: Literal["openwakeword", "porcupine"] = "openwakeword"
    model: str = "hey_jarvis"
    threshold: float = Field(0.5, ge=0.0, le=1.0)


class AudioConfig(_Strict):
    device: str | int = "default"
    silence_ms: int = Field(700, ge=100, le=5000)
    start_timeout_s: float = Field(5, ge=1, le=15)
    max_record_s: int = Field(10, ge=1, le=30)
    vad_aggressiveness: int = Field(2, ge=0, le=3)


class SttConfig(_Strict):
    model: str = "base.en"
    language: str = "en"


class LlmConfig(_Strict):
    host: str = "http://127.0.0.1:11434"
    model: str = "qwen3.5:4b"
    timeout_s: int = Field(30, ge=1, le=120)
    max_steps: int = Field(8, ge=1, le=8)
    # False: load the model when a command needs it, and let it go after
    # `keep_alive` without one. True: load it at start-up.
    preload: bool = False
    keep_alive: str = "10m"
    # None = use whatever context Ollama has loaded. A value that differs from
    # the loaded one makes Ollama reload the whole model (minutes on battery).
    num_ctx: int | None = Field(None, ge=2048, le=32768)
    think: bool = False  # Qwen3 "thinking" is slow on CPU; plans don't need it


class ExecutorConfig(_Strict):
    step_delay_ms: int = Field(300, ge=0, le=5000)
    confirm_timeout_s: int = Field(10, ge=1, le=60)


class HotkeysConfig(_Strict):
    panic: str = "ctrl+alt+j"
    push_to_talk: str = "ctrl+alt+space"


class UiConfig(_Strict):
    overlay: bool = True
    overlay_position: Literal["bottom", "top"] = "bottom"


class PrivacyConfig(_Strict):
    keep_audio: bool = False
    log_days: int = Field(7, ge=1, le=365)


class Config(_Strict):
    wake_word: WakeWordConfig = WakeWordConfig()
    audio: AudioConfig = AudioConfig()
    stt: SttConfig = SttConfig()
    llm: LlmConfig = LlmConfig()
    executor: ExecutorConfig = ExecutorConfig()
    hotkeys: HotkeysConfig = HotkeysConfig()
    ui: UiConfig = UiConfig()
    privacy: PrivacyConfig = PrivacyConfig()


def config_path(name: str) -> Path:
    """Return the user copy of a config file if it exists, else the default."""
    user = USER_CONFIG_DIR / name
    return user if user.exists() else PACKAGE_CONFIG_DIR / name


def load_yaml(name: str) -> Any:
    with config_path(name).open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_config() -> Config:
    return Config.model_validate(load_yaml("config.yaml"))


def load_apps() -> dict[str, dict[str, str]]:
    """apps.yaml: friendly name -> {target, window}."""
    return {str(k).lower(): v for k, v in load_yaml("apps.yaml").items()}


def load_learned(path: Path) -> dict[str, dict[str, str]]:
    """Apps approved earlier, in the apps.yaml format. A damaged file is ignored."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return {str(k).lower(): {"target": str(v["target"]), "window": str(v["window"])} for k, v in raw.items()}
    except FileNotFoundError:
        return {}
    except (OSError, yaml.YAMLError, AttributeError, KeyError, TypeError) as e:
        log.warning("ignoring %s: %r", path, e)
        return {}


def save_learned(path: Path, apps: dict[str, dict[str, str]]) -> None:
    text = "# Apps you approved once; Bindu opens them without asking. Delete an entry to be asked again.\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text + yaml.safe_dump(apps, allow_unicode=True), encoding="utf-8")
    tmp.replace(path)


def load_sites() -> tuple[dict[str, str], dict[str, str]]:
    """sites.yaml: (site name -> URL, engine -> search URL template)."""
    raw = dict(load_yaml("sites.yaml"))
    search = raw.pop("_search", {}) or {}
    return {str(k).lower(): v for k, v in raw.items()}, search


def load_commands() -> dict[str, dict[str, Any]]:
    """commands.yaml: phrase -> one plan step {ability, args}."""
    return dict(load_yaml("commands.yaml"))
