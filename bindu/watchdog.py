"""Keeps Bindu running: `Bindu.exe --supervise` starts it and starts it again after a crash.

Task Scheduler's own "restart on failure" only covers a program that could not
be launched, not one that crashed later. Quit in the tray menu ends both.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from typing import Callable

log = logging.getLogger(__name__)

ALREADY_RUNNING = 3  # exit code: another Bindu is there, so there is nothing to look after
RESTART_DELAY_S = 5
MAX_CRASHES, WINDOW_S = 5, 600  # give up when it keeps crashing


def command() -> list[str]:
    return [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "bindu"]


def _run_once() -> int:
    # Without this, PyInstaller treats the same exe as a helper of this process.
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    return subprocess.call(command(), env=env)


def supervise(run: Callable[[], int] = _run_once, sleep: Callable[[float], None] = time.sleep,
              clock: Callable[[], float] = time.monotonic) -> int:
    crashes: list[float] = []
    while True:
        code = run()
        if code in (0, ALREADY_RUNNING):
            return 0
        now = clock()
        crashes = [t for t in crashes if now - t < WINDOW_S] + [now]
        if len(crashes) >= MAX_CRASHES:
            log.error("Bindu crashed %d times in a row (exit code %d); giving up", len(crashes), code)
            return 1
        log.warning("Bindu stopped unexpectedly (exit code %d); starting it again", code)
        sleep(RESTART_DELAY_S)
