"""Bindu entry point.

    python -m bindu                  run the assistant (tray icon, wake word, push-to-talk)
    python -m bindu --console        type commands or JSON plans instead of speaking
    python -m bindu --check          start-up check: mic, models, Ollama
    python -m bindu --mic-test       show the microphone level for 10 seconds
    python -m bindu --wake-test      print wake-word scores while you talk
    python -m bindu --listen         push-to-talk free test: say one command, see the text
    python -m bindu --download-models  fetch wake-word and Whisper models for offline use
    python -m bindu --overlay-demo   show the floating pill in each of its states
    python -m bindu --golden         score the LLM planner on tests/commands_golden.yaml

`--supervise` runs the assistant and restarts it after a crash (used at login).
Add --dry-run to log actions instead of doing them.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from bindu import __version__
from bindu.config import LEARNED_APPS, LOG_DIR, load_config

log = logging.getLogger("bindu")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bindu", description="Offline voice assistant for Windows.")
    p.add_argument("--version", action="version", version=f"Bindu {__version__}")
    mode = p.add_mutually_exclusive_group()
    for flag in ("console", "check", "mic-test", "wake-test", "listen", "download-models", "overlay-demo", "golden", "supervise"):
        mode.add_argument(f"--{flag}", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="log actions instead of doing them")
    p.add_argument("--no-tray", action="store_true", help="run the assistant without a tray icon")
    p.add_argument("--verbose", "-v", action="store_true")
    args = p.parse_args(argv)

    from bindu.log import setup_logging

    setup_logging(LOG_DIR, console=args.verbose and sys.stdout is not None,
                  level=logging.DEBUG if args.verbose else logging.INFO)
    if args.supervise:
        from bindu.watchdog import supervise

        return supervise()
    config = load_config()

    if args.console:
        return console(config, args.dry_run)
    if args.check:
        return check(config)
    if args.mic_test:
        return mic_test(config)
    if args.wake_test:
        return wake_test(config)
    if args.listen:
        return listen(config)
    if args.download_models:
        return download_models(config)
    if args.overlay_demo:
        return overlay_demo(config)
    if args.golden:
        from bindu.golden import run_golden

        return run_golden(config)
    return run_app(config, args.dry_run, tray=not args.no_tray)


def run_app(config, dry_run: bool, tray: bool) -> int:
    from bindu.app import VoiceApp, single_instance
    from bindu.watchdog import ALREADY_RUNNING

    release = single_instance()
    if release is None:
        log.warning("Bindu is already running")
        print("Bindu is already running.")
        return ALREADY_RUNNING
    try:
        log.info("Bindu %s starting (dry run: %s)", __version__, dry_run)
        VoiceApp(config, dry_run=dry_run, with_tray=tray).run()
    except Exception:
        log.exception("Bindu crashed")
        if getattr(sys, "frozen", False):
            return 1  # an error box would keep the process alive, and so keep it from being restarted
        raise
    finally:
        release()
    return 0


def console(config, dry_run: bool) -> int:
    from bindu.abilities.backend import DryRunBackend
    from bindu.abilities.installed import InstalledApps, start_menu_apps
    from bindu.app import Brain
    from bindu.brain.planner import PlanError, validate
    from bindu.log import CommandLog
    from bindu.ui.confirm import ConsoleConfirmer

    if dry_run:
        backend = DryRunBackend()
    else:
        from bindu.abilities.backend import WindowsBackend

        backend = WindowsBackend()
    brain = Brain(config, backend, ConsoleConfirmer(), CommandLog(LOG_DIR, config.privacy.log_days),
                  InstalledApps(start_menu_apps), None if dry_run else LEARNED_APPS)
    print(f"Bindu {__version__} console{' (dry run)' if dry_run else ''}. Type a command, a JSON plan, or 'quit'.")
    if not dry_run:
        print("Keys and typing go to whichever window has focus. Ctrl+C or 'quit' to leave.")
    while True:
        try:
            line = input("bindu> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if line.lower() in ("quit", "exit", "q"):
            return 0
        if not line:
            continue
        mark = len(getattr(backend, "calls", []))
        if line.startswith("{"):
            try:
                plan = validate(line, brain.ctx, config.llm.max_steps)
            except PlanError as e:
                print("  invalid plan:\n   - " + "\n   - ".join(e.problems))
                continue
            result = brain.executor.run(plan)
            print(f"  {result.status} in {result.ms} ms")
            for r in result.results:
                print(f"   {r.step}. {r.ability}: {'ok' if r.ok else 'FAILED ' + str(r.error)}"
                      + (f" ({r.detail})" if r.detail else ""))
        else:
            rec = brain.handle(line)
            print(f"  route={rec.route} status={rec.status} timing={rec.timing_ms}")
            if rec.plan:
                for i, s in enumerate(rec.plan["steps"]):
                    print(f"   {i}. {s['ability']} {json.dumps(s['args'], ensure_ascii=False)}")
            if rec.error:
                print(f"  {rec.error}")
        if dry_run:
            for name, call_args in backend.calls[mark:]:
                print(f"   [dry run] {name}{call_args}")


def check(config) -> int:
    from bindu.app import VoiceApp

    app = VoiceApp(config, dry_run=True, with_tray=False)
    t0 = time.perf_counter()
    problems = app.startup_check(report=lambda m: print(f"  {m}", flush=True))
    app.mic.stop()
    print(f"microphone : {app.mic.device_name()}")
    print(f"wake word  : {config.wake_word.model} (threshold {config.wake_word.threshold})")
    print(f"whisper    : {config.stt.model}")
    print(f"LLM        : {config.llm.model} at {config.llm.host}")
    print(f"took {time.perf_counter() - t0:.1f} s")
    if problems:
        print("\nProblems:\n - " + "\n - ".join(problems))
        return 1
    print("\nAll good.")
    return 0


def mic_test(config, seconds: float = 10) -> int:
    from bindu.audio.mic import Mic, level

    with Mic(config.audio.device) as mic:
        print(f"Microphone: {mic.device_name()}. Speak; the bar should move. ({seconds:.0f} s)")
        end = time.monotonic() + seconds
        peak = 0.0
        while time.monotonic() < end:
            frame = mic.read()
            if frame is None:
                continue
            lv = level(frame)
            peak = max(peak, lv)
            print(f"\r{'#' * int(lv * 50):<50} {lv:4.2f}", end="", flush=True)
    print(f"\npeak level {peak:.2f}" + ("  (very quiet: check the input device and its volume)" if peak < 0.05 else ""))
    return 0


def wake_test(config) -> int:
    from bindu.audio.mic import Mic
    from bindu.audio.wakeword import WakeWord

    wake = WakeWord(config.wake_word.model, config.wake_word.threshold)
    wake.load()
    count = 0
    with Mic(config.audio.device) as mic:
        print(f"Say '{config.wake_word.model.replace('_', ' ')}'. Threshold {wake.threshold}. Ctrl+C to stop.")
        try:
            while True:
                frame = mic.read()
                if frame is None:
                    continue
                if wake.detect(frame):
                    count += 1
                    print(f"\rWAKE #{count}  score {wake.last_score:.2f}" + " " * 30)
                else:
                    s = wake.last_score
                    print(f"\r{'#' * int(s * 40):<40} {s:4.2f}", end="", flush=True)
        except KeyboardInterrupt:
            print(f"\n{count} wake-ups")
    return 0


def listen(config) -> int:
    """Record one command with the VAD (no wake word) and print what Whisper heard."""
    from bindu.audio.mic import Mic
    from bindu.audio.recorder import Recorder, webrtc_vad
    from bindu.stt.whisper import Transcriber
    from bindu.app import _whisper_dir

    stt = Transcriber(config.stt.model, config.stt.language, download_root=_whisper_dir())
    print("Loading Whisper...")
    stt.load()
    rec = Recorder(config.audio.silence_ms, config.audio.max_record_s, webrtc_vad(config.audio.vad_aggressiveness))
    with Mic(config.audio.device) as mic:
        while True:
            try:
                input("Press Enter, then speak one command (Ctrl+C to stop)... ")
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            mic.clear()
            rec.start()
            while True:
                frame = mic.read(2)
                if frame is not None and rec.feed(frame):
                    break
            text = stt.transcribe(rec.audio())
            print(f"  [{rec.stop_reason}, {rec.elapsed_ms} ms audio, {stt.last_ms} ms to transcribe] {text!r}")


def overlay_demo(config) -> int:
    from bindu.events import Event, EventType, State
    from bindu.ui.overlay import Overlay

    overlay = Overlay(config.ui.overlay_position, on_dismiss=lambda layer: print(f"closed with x ({layer})"))
    overlay.start()

    def show(seconds: float, type_: EventType, **data) -> None:
        overlay.observe(Event(type_, data))
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            overlay.set_level(abs(time.monotonic() % 0.8 - 0.4) * 0.7)  # pretend you are talking
            time.sleep(0.05)

    show(2.5, EventType.WAKE)
    show(0.6, EventType.UTTERANCE, speech=True)
    show(2.0, EventType.TRANSCRIPT, text="open notepad and type hello")
    show(1.5, EventType.STATE, state=State.ACTING)
    show(2.5, EventType.CONFIRM_REQUEST, text="close Notepad?")
    show(1.8, EventType.COMMAND_DONE, status="done", heard="open notepad and type hello")
    show(2.8, EventType.COMMAND_DONE, status="rejected", heard="order me a pizza")
    overlay.stop()
    return 0


def download_models(config) -> int:
    from bindu.audio.wakeword import download_models as fetch_wake
    from bindu.stt.whisper import Transcriber
    from bindu.app import _whisper_dir

    print(f"Wake-word model '{config.wake_word.model}'...")
    print(f"  saved in {fetch_wake([config.wake_word.model])}")
    print(f"Whisper '{config.stt.model}'...")
    Transcriber(config.stt.model, download_root=_whisper_dir()).load()
    print(f"  saved in {_whisper_dir()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
