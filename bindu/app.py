"""The running assistant: wires microphone, wake word, speech-to-text, router,
planner, executor, tray and logs together.

Threads:
- main: the tray icon (pystray needs it).
- audio: reads the mic, runs the wake word, records commands.
- speech: turns recordings into text and routes them. "stop" is handled here
  at once, even while a command is running.
- command: plans (LLM), confirms and executes one command at a time.
- overlay: draws the floating pill while there is something to show.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from bindu.abilities.backend import Backend, DryRunBackend
from bindu.abilities.installed import InstalledApps, app_target, learnable, start_menu_apps
from bindu.abilities.registry import Context, load_all
from bindu.brain.llm_client import LLMError, OllamaClient
from bindu.brain.planner import Planner, ValidPlan, closes_unlisted
from bindu.brain.router import Router
from bindu.config import (
    LEARNED_APPS, LOG_DIR, Config, load_apps, load_commands, load_learned, load_sites, save_learned,
)
from bindu.events import EventType, State, notify, subscribe
from bindu.executor import Confirmer, Executor
from bindu.log import CommandLog
from bindu.ui import sounds

log = logging.getLogger(__name__)

# The end of "Jarvis" and the wake beep reach the microphone after the wake-up
# (up to ~720 ms in real logs) and must not count as the command.
LEAD_IN_MS = 800

# A working microphone delivers a frame every 80 ms, even in silence.
MIC_LOST_S = 5


@dataclass
class CommandRecord:
    heard: str
    route: str = ""
    plan: dict[str, Any] | None = None
    confirmed: bool | None = None
    results: list[dict[str, Any]] = field(default_factory=list)
    timing_ms: dict[str, int] = field(default_factory=dict)
    status: str = ""
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        if d["error"] is None:
            d.pop("error")
        return d


class Brain:
    """Text in, action out. Used by the voice app and by the console."""

    def __init__(self, config: Config, backend: Backend, confirmer: Confirmer | None = None,
                 command_log: CommandLog | None = None, installed: InstalledApps | None = None,
                 learned_path: Path | None = None):
        load_all()
        self.config = config
        self.learned_path = learned_path  # None (dry run): remember until exit only
        self.learned = load_learned(learned_path) if learned_path else {}
        sites, search = load_sites()
        self.ctx = Context(backend, {**self.learned, **load_apps()}, sites, search, installed=installed)
        self.router = Router(load_commands(), self.ctx, config.llm.max_steps)
        self.llm = OllamaClient(config.llm)
        self.planner = Planner(self.llm, self.ctx, config.llm.max_steps)
        self.executor = Executor(self.ctx, config.executor.step_delay_ms, confirmer)
        self.command_log = command_log
        self._planning = threading.Lock()

    @property
    def busy(self) -> bool:
        return self.executor.busy or self._planning.locked()

    def stop(self) -> None:
        self.executor.cancel()

    def handle(self, text: str, timing: dict[str, int] | None = None) -> CommandRecord:
        rec = CommandRecord(heard=text, timing_ms=dict(timing or {}))
        route = self.router.route(text)
        rec.route = route.kind

        if route.kind == "empty":
            rec.status = "not_understood"
            return self._finish(rec, sound="error")
        if route.kind == "stop":
            self.stop()
            rec.status = "cancelled"
            return self._finish(rec, sound="cancel")

        self.executor.ctx.cancel.clear()  # a "stop" from earlier must not cancel this one
        plan: ValidPlan | None = route.plan
        if plan is None:  # LLM path
            notify(EventType.STATE, state=State.THINKING)
            t0 = time.perf_counter()
            with self._planning:
                try:
                    self._load_llm()
                    outcome = self.planner.plan(route.text)
                except LLMError as e:
                    rec.status, rec.error = "failed", str(e)
                    rec.timing_ms["llm"] = _ms(t0)
                    return self._finish(rec, sound="error")
            rec.timing_ms["llm"] = _ms(t0)
            if getattr(self.planner.client, "cache_missed", False):  # e.g. Ollama reloaded the model
                self._warm_up_later()
            if outcome.status != "ok":
                rec.status = outcome.status
                rec.plan = outcome.plan.as_dict() if outcome.plan else None
                rec.error = "; ".join(outcome.problems) or None
                return self._finish(rec, sound="error")
            plan = outcome.plan
            if self.executor.ctx.cancel.is_set():  # "stop" said while thinking
                rec.status = "cancelled"
                rec.plan = plan.as_dict()
                return self._finish(rec, sound="cancel")

        rec.plan = plan.as_dict()
        result = self.executor.run(plan)
        rec.confirmed = result.confirmed
        rec.results = [r.as_dict() for r in result.results]
        rec.timing_ms["exec"] = result.ms
        rec.status, rec.error = result.status, result.error
        if result.confirmed:
            for r in result.results:
                step = plan.steps[r.step]
                if r.ok and step.ability == "open_installed_app":
                    self._learn(step.args.name)
                elif r.ok and closes_unlisted(step.ability, step.args, self.ctx):
                    self._learn(step.args.app)
        if result.status == "failed":
            rec.error = next((r.error for r in result.results if not r.ok), None)
        return self._finish(rec, sound={"failed": "error", "cancelled": "cancel"}.get(result.status))

    def _learn(self, name: str) -> None:
        """You approved this app: list it, so next time it opens without a question."""
        if not learnable(name):
            return
        entry = {"target": app_target(self.ctx.installed.app_id(name)), "window": name}
        self.learned[name.lower()] = entry
        self.ctx.apps[name.lower()] = entry
        self.router.refresh()
        self.planner.refresh()
        self._warm_up_later()  # the LLM's instructions name the listed apps
        log.info("remembered %s: it opens without asking from now on", name)
        if self.learned_path is not None:
            try:
                save_learned(self.learned_path, self.learned)
            except OSError:
                log.exception("could not save %s", self.learned_path)

    def _load_llm(self) -> None:
        """Load the model if Ollama dropped it (or never had it): that takes longer than a normal answer."""
        if self.planner.client.loaded():
            return
        log.info("loading the LLM")
        notify(EventType.STATE, state=State.THINKING, detail="Waking up the model, up to a minute…")
        t0 = time.perf_counter()
        self.planner.warm_up()
        log.info("LLM loaded in %.1f s", time.perf_counter() - t0)

    def _warm_up_later(self) -> None:
        def run() -> None:
            try:
                if self.config.llm.preload or self.planner.client.loaded():
                    self.planner.warm_up()
            except LLMError as e:
                log.warning("could not prepare the LLM: %s", e)

        threading.Thread(target=run, name="llm-warm-up", daemon=True).start()

    def _finish(self, rec: CommandRecord, sound: str | None = None) -> CommandRecord:
        if sound:
            sounds.play(sound)
        if self.command_log is not None:
            try:
                self.command_log.write(rec.as_dict())
            except OSError:
                log.exception("could not write the command log")
        notify(EventType.COMMAND_DONE, **rec.as_dict())
        return rec


class VoiceApp:
    """Microphone -> wake word / push-to-talk -> Whisper -> Brain, with a tray icon."""

    def __init__(self, config: Config, dry_run: bool = False, with_tray: bool = True):
        from bindu.audio.mic import Mic, level
        from bindu.audio.recorder import Recorder, webrtc_vad
        from bindu.audio.wakeword import WakeWord
        from bindu.stt.whisper import Transcriber
        from bindu.ui.confirm import KeyConfirmer
        from bindu.ui.hotkeys import KeyboardHub

        self.config = config
        self.hub = KeyboardHub()
        self.tray = None
        if with_tray:
            from bindu.ui.tray import Tray

            self.tray = Tray(self.set_paused, self.quit, self.hub.answer, str(LOG_DIR))
        self.overlay = None
        if config.ui.overlay:
            from bindu.ui.overlay import Overlay

            self.overlay = Overlay(config.ui.overlay_position, config.audio.max_record_s + 2, self.dismiss)
        backend: Backend = DryRunBackend() if dry_run else _windows_backend()
        self.command_log = CommandLog(LOG_DIR, config.privacy.log_days)
        self.brain = Brain(config, backend, KeyConfirmer(self.hub, self.tray, config.executor.confirm_timeout_s),
                           self.command_log, InstalledApps(start_menu_apps),
                           None if dry_run else LEARNED_APPS)

        self.mic = Mic(config.audio.device)
        self._loudness = level
        self.wake = WakeWord(config.wake_word.model, config.wake_word.threshold)
        self.recorder = Recorder(config.audio.silence_ms, config.audio.max_record_s,
                                 webrtc_vad(config.audio.vad_aggressiveness),
                                 no_speech_s=config.audio.start_timeout_s, lead_in_ms=LEAD_IN_MS)
        self.vocab = ["Jarvis", *self.brain.ctx.apps, *self.brain.ctx.sites, "volume", "scroll", "next page"]
        self.stt = Transcriber(config.stt.model, config.stt.language, self.vocab, download_root=_whisper_dir())

        self.utterances: "queue.Queue[tuple[Any, int]]" = queue.Queue()
        self.paused = False
        self.running = threading.Event()
        self._ptt = threading.Event()
        self._ptt_released = threading.Event()
        self._command_thread: threading.Thread | None = None
        self._mic_lost = False
        self._recording_no = 0  # × makes the current number stale, so its audio is dropped
        self._drop_recording = threading.Event()

    # --- control ------------------------------------------------------------
    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        notify(EventType.STATE, state=State.PAUSED if paused else State.LISTENING)
        log.info("paused" if paused else "resumed")

    def quit(self) -> None:
        self.running.clear()
        self.brain.stop()

    def panic(self) -> None:
        log.info("panic hotkey")
        self.brain.stop()
        self.hub.answer(False)
        sounds.play("cancel")

    def dismiss(self, layer: str) -> None:
        """× on the pill: cancel what it was showing."""
        log.info("closed with x (%s)", layer)
        if layer in ("listen", "hear"):
            self._recording_no += 1
            self._drop_recording.set()
        elif layer == "work":
            self.brain.stop()
            self.hub.answer(False)

    def _ptt_start(self) -> None:
        if not self.paused:
            self._ptt_released.clear()
            self._ptt.set()

    def _ptt_end(self) -> None:
        self._ptt_released.set()

    # --- threads ------------------------------------------------------------
    def _audio_loop(self) -> None:
        recording = False
        number = 0
        while self.running.is_set():
            frame = self.mic.read(0.5)
            if frame is None:
                if self.mic.silent_for() > MIC_LOST_S:
                    self._reopen_mic()
                    recording = False
                continue
            if self.paused and not recording:
                continue
            if recording and self._drop_recording.is_set():
                recording = False
                self.wake.reset()
            if not recording:
                self._drop_recording.clear()
                if self._ptt.is_set():
                    self._ptt.clear()
                    self.recorder.start(hold=True)
                    recording, number = True, self._recording_no
                    notify(EventType.WAKE)
                    sounds.play("wake")
                elif self.wake.detect(frame):
                    log.info("wake word (score %.2f)", self.wake.last_score)
                    self.recorder.start(hold=False)
                    recording, number = True, self._recording_no
                    notify(EventType.WAKE, score=self.wake.last_score)
                    sounds.play("wake")
                continue
            if self.overlay is not None:
                self.overlay.set_level(self._loudness(frame))
            done = self.recorder.feed(frame)
            if self.recorder.hold and self._ptt_released.is_set():
                self.recorder.release()
                done = True
            if done:
                recording = False
                speech = self.recorder.has_speech or self.recorder.hold
                notify(EventType.UTTERANCE, speech=speech)
                if speech:
                    self.utterances.put((self.recorder.audio(), number))
                else:
                    log.info("woke up but heard nothing")
                    sounds.play("error")
                self.wake.reset()

    def _reopen_mic(self) -> None:
        try:
            self.mic.reopen()
        except Exception as e:
            if not self._mic_lost:
                log.warning("microphone lost, trying again every %d s: %s", MIC_LOST_S, e)
                self._mic_lost = True
                if self.tray is not None:
                    self.tray.set_error("no microphone")
            return
        log.info("microphone is back")
        self.wake.reset()
        if self._mic_lost:
            self._mic_lost = False
            if self.tray is not None:
                self.tray.set_error(None)

    def _speech_loop(self) -> None:
        while self.running.is_set():
            try:
                audio, number = self.utterances.get(timeout=0.5)
            except queue.Empty:
                continue
            if number != self._recording_no:
                continue
            try:
                text = self.stt.transcribe(audio)
            except Exception:
                log.exception("speech-to-text failed")
                notify(EventType.ERROR, text="I couldn't make out the words")
                sounds.play("error")
                continue
            if number != self._recording_no:  # × was clicked meanwhile
                continue
            log.info("heard: %r (%d ms)", text, self.stt.last_ms)
            notify(EventType.TRANSCRIPT, text=text)
            timing = {"stt": self.stt.last_ms}
            route = self.brain.router.route(text)
            if route.kind == "stop":
                self.panic()
                self.brain._finish(CommandRecord(text, "stop", timing_ms=timing, status="cancelled"))
                continue
            if self.brain.busy:
                log.info("busy, ignored: %r", text)
                notify(EventType.ERROR, text="Still working on the last command")
                sounds.play("busy")
                continue
            self._command_thread = threading.Thread(target=self._run_command, args=(text, timing), daemon=True)
            self._command_thread.start()

    def _run_command(self, text: str, timing: dict[str, int]) -> None:
        try:
            rec = self.brain.handle(text, timing)
            log.info("command %s: %s", rec.status, rec.as_dict())
        except Exception:
            log.exception("command crashed")
            notify(EventType.ERROR)
            sounds.play("error")
        finally:
            notify(EventType.STATE, state=State.PAUSED if self.paused else State.LISTENING)

    # --- start-up -----------------------------------------------------------
    def startup_check(self, report: Callable[[str], None] | None = None) -> list[str]:
        """Mic, wake-word model, Whisper and Ollama. Returns the problems found."""
        report = report or (lambda _msg: None)
        problems: list[str] = []

        def step(name: str, fn: Callable[[], None], hint: str = "") -> None:
            t0 = time.perf_counter()
            report(f"{name}...")
            try:
                fn()
                report(f"{name}: ok ({time.perf_counter() - t0:.1f} s)")
            except Exception as e:
                problems.append(f"{name}: {e}{hint}")
                report(f"{name}: FAILED ({time.perf_counter() - t0:.1f} s): {e}")

        step("microphone", self.mic.start)
        step("wake word", self.wake.load)
        step("speech-to-text", self.stt.load)
        step("LLM (Ollama)", self.brain.llm.check, " (fast commands still work)")
        if self.config.llm.preload and not any(p.startswith("LLM") for p in problems):
            step("LLM warm-up", self.brain.planner.warm_up, " (fast commands still work)")
        return problems

    def _load_installed(self) -> None:
        """List the installed apps early, and teach their names to speech-to-text."""
        names = self.brain.ctx.installed.vocabulary()
        self.stt.set_vocabulary(list(dict.fromkeys([*names, *self.vocab])))

    def _retry_llm(self) -> None:
        """Ollama may start after Bindu: keep checking until it answers."""
        while self.running.is_set():
            time.sleep(30)
            try:
                self.brain.llm.check()
                if self.config.llm.preload:
                    self.brain.planner.warm_up()
            except LLMError:
                continue
            log.info("LLM is ready now")
            if self.tray is not None and not self._mic_lost:
                self.tray.set_error(None)
            return

    def start_workers(self) -> None:
        self.running.set()
        if self.overlay is not None:
            subscribe(self.overlay.observe)
            self.overlay.start()
        self.command_log.cleanup()
        threading.Thread(target=self._load_installed, name="installed-apps", daemon=True).start()
        problems = self.startup_check()
        for p in problems:
            log.warning("start-up check: %s", p)
        self._mic_lost = any(p.startswith("microphone") for p in problems)  # the audio loop keeps trying
        if self.tray is not None and problems:
            self.tray.set_error(problems[0])
            self.tray.notify("\n".join(problems), "Bindu: start-up problem")
        if any(p.startswith("wake word") for p in problems):
            log.error("cannot listen; voice input disabled until restart")
        else:
            threading.Thread(target=self._audio_loop, name="audio", daemon=True).start()
        threading.Thread(target=self._speech_loop, name="speech", daemon=True).start()
        if any(p.startswith("LLM") for p in problems):
            threading.Thread(target=self._retry_llm, name="llm-retry", daemon=True).start()

        self.hub.add_hotkey(self.config.hotkeys.panic, self.panic)
        self.hub.add_hold(self.config.hotkeys.push_to_talk, self._ptt_start, self._ptt_end)
        self.hub.start()
        notify(EventType.STATE, state=State.LISTENING)
        log.info("Bindu is listening")

    def run(self) -> None:
        if self.tray is None:
            self.start_workers()
            try:
                while self.running.is_set():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
        else:
            subscribe(self.tray.observe)
            self.tray.run(self.start_workers)
        self.shutdown()

    def shutdown(self) -> None:
        self.running.clear()
        self.brain.stop()
        self.hub.stop()
        self.mic.stop()
        if self.overlay is not None:
            self.overlay.stop()
        log.info("Bindu stopped")


def _windows_backend() -> Backend:
    from bindu.abilities.backend import WindowsBackend

    return WindowsBackend()


def _whisper_dir() -> str:
    from bindu.audio.wakeword import MODEL_DIR

    return str(MODEL_DIR.parent / "whisper")


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def single_instance(name: str = "Local\\BinduVoiceAssistant") -> Callable[[], None] | None:
    """Hold a named mutex; None if another Bindu is already running."""
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, name)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return None
    return lambda: kernel32.CloseHandle(ctypes.c_void_p(handle))
