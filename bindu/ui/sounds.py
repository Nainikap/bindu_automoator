"""Short beeps so you know what Bindu is doing without looking (it never speaks)."""

from __future__ import annotations

import threading

PATTERNS = {
    "wake": [(880, 90)],                 # listening for your command
    "ok": [(1320, 60)],                  # command understood
    "error": [(330, 220)],               # not understood / failed
    "cancel": [(520, 90), (390, 140)],   # cancelled / stopped
    "confirm": [(660, 90), (880, 90)],   # waiting for Enter / Esc
    "busy": [(330, 70), (330, 70)],      # still working on the last command
}

enabled = True


def play(name: str) -> None:
    if not enabled:
        return

    def run() -> None:
        try:
            import winsound

            for freq, ms in PATTERNS[name]:
                winsound.Beep(freq, ms)
        except Exception:
            pass

    threading.Thread(target=run, daemon=True).start()
