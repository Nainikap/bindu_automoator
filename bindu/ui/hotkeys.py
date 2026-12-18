"""Global keyboard: panic hotkey, push-to-talk, and Enter/Esc for confirmations.

One low-level pynput listener watches real (not injected) key events. The
last key of a hotkey is swallowed so it doesn't also reach the active app,
and during a confirmation Enter and Esc are swallowed too.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger(__name__)

WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
LLKHF_INJECTED = 0x10
VK_ENTER, VK_ESC = 0x0D, 0x1B

_VK_NAMES = {
    0x10: "shift", 0xA0: "shift", 0xA1: "shift",
    0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl",
    0x12: "alt", 0xA4: "alt", 0xA5: "alt",
    0x5B: "win", 0x5C: "win",
    0x20: "space", 0x0D: "enter", 0x1B: "esc", 0x09: "tab",
    **{0x70 + i: f"f{i + 1}" for i in range(12)},
    **{vk: chr(vk).lower() for vk in range(0x41, 0x5B)},
    **{vk: chr(vk) for vk in range(0x30, 0x3A)},
}


def vk_name(vk: int) -> str | None:
    return _VK_NAMES.get(vk)


def parse_combo(text: str) -> frozenset[str]:
    """'ctrl+alt+j' -> {'ctrl', 'alt', 'j'}"""
    aliases = {"control": "ctrl", "escape": "esc", "return": "enter", "windows": "win", "cmd": "win"}
    keys = [aliases.get(k.strip().lower(), k.strip().lower()) for k in text.split("+") if k.strip()]
    unknown = [k for k in keys if k not in set(_VK_NAMES.values())]
    if unknown or not keys:
        raise ValueError(f"unknown key(s) in hotkey '{text}': {unknown}")
    return frozenset(keys)


@dataclass
class _Hold:
    combo: frozenset[str]
    on_start: Callable[[], None]
    on_end: Callable[[], None]
    active: bool = False


class KeyboardHub:
    def __init__(self) -> None:
        self.pressed: set[str] = set()
        self._hotkeys: list[tuple[frozenset[str], Callable[[], None]]] = []
        self._holds: list[_Hold] = []
        self._swallow_up: set[str] = set()
        self._confirm_event: threading.Event | None = None
        self._confirm_answer: bool | None = None
        self._lock = threading.Lock()
        self._listener = None

    def add_hotkey(self, combo: str, callback: Callable[[], None]) -> None:
        self._hotkeys.append((parse_combo(combo), callback))

    def add_hold(self, combo: str, on_start: Callable[[], None], on_end: Callable[[], None]) -> None:
        self._holds.append(_Hold(parse_combo(combo), on_start, on_end))

    # --- confirmation ---------------------------------------------------------
    def ask(self, timeout: float) -> bool | None:
        """Wait for Enter (True) or Esc (False); None after `timeout` seconds."""
        with self._lock:
            self._confirm_event = threading.Event()
            self._confirm_answer = None
            event = self._confirm_event
        event.wait(timeout)
        with self._lock:
            answer = self._confirm_answer
            self._confirm_event = None
        return answer

    def answer(self, value: bool) -> None:
        """Answer a pending confirmation from elsewhere (tray menu, voice)."""
        with self._lock:
            if self._confirm_event is not None:
                self._confirm_answer = value
                self._confirm_event.set()

    # --- key handling ---------------------------------------------------------
    def handle(self, msg: int, vk: int, injected: bool = False) -> bool:
        """Process one key event. Returns True if it should be swallowed."""
        if injected:
            return False
        name = vk_name(vk)
        if name is None:
            return False
        down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        up = msg in (WM_KEYUP, WM_SYSKEYUP)

        if down:
            repeat = name in self.pressed
            self.pressed.add(name)
            if self._confirm_event is not None and vk in (VK_ENTER, VK_ESC):
                self.answer(vk == VK_ENTER)
                self._swallow_up.add(name)
                return True
            swallow = False
            if not repeat:
                for combo, callback in self._hotkeys:
                    if name in combo and combo == frozenset(self.pressed):
                        self._call(callback)
                        swallow = True
                for hold in self._holds:
                    if not hold.active and name in hold.combo and hold.combo <= self.pressed:
                        hold.active = True
                        self._call(hold.on_start)
                        swallow = True
            else:
                swallow = name in self._swallow_up
            if swallow:
                self._swallow_up.add(name)
            return swallow

        if up:
            self.pressed.discard(name)
            for hold in self._holds:
                if hold.active and name in hold.combo:
                    hold.active = False
                    self._call(hold.on_end)
            if name in self._swallow_up:
                self._swallow_up.discard(name)
                return name not in ("ctrl", "alt", "shift", "win")  # never leave a modifier stuck
        return False

    @staticmethod
    def _call(fn: Callable[[], None]) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def start(self) -> None:
        from pynput import keyboard

        def win32_filter(msg, data):
            if self.handle(msg, data.vkCode, bool(data.flags & LLKHF_INJECTED)):
                listener.suppress_event()
            return True

        listener = keyboard.Listener(win32_event_filter=win32_filter)
        listener.daemon = True
        listener.start()
        self._listener = listener

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
