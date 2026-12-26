"""The small floating pill that shows what Bindu is doing.

It appears on "Jarvis" (or push-to-talk), follows the command and fades away.

It must never take focus: Bindu types into whichever window is in front. So it
is a non-activating, click-through, layered window, and it only exists while
something is shown (an idle Bindu has no window and draws nothing).

The × on its corner is a second tiny window, the only part that takes clicks
(but still never focus). It closes the pill at once and cancels what it showed.

`OverlayModel` decides what to show (plain logic, no Windows calls);
`Overlay` draws it from its own thread.
"""

from __future__ import annotations

import ctypes
import logging
import math
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable

import numpy as np

from bindu.events import Event, EventType, State

log = logging.getLogger(__name__)

# --- what to show --------------------------------------------------------------


@dataclass(frozen=True)
class View:
    kind: str  # listening | thinking | acting | confirm | done | cancelled | error
    text: str


LAYERS = ("flash", "listen", "hear", "work")  # first one present wins


class OverlayModel:
    """Turns events into the one thing to show now.

    Layers, because you can speak ("stop") while a command is still running:
    the listening view covers the running command, which then comes back.
    """

    def __init__(self, max_listen_s: float = 12):
        self.max_listen_s = max_listen_s
        self._layers: dict[str, tuple[View, float | None]] = {}
        self._heard = ""
        self._muted = False  # × was clicked: say nothing more about the running command
        self._lock = threading.Lock()

    def view(self, now: float | None = None) -> View | None:
        now = time.monotonic() if now is None else now
        with self._lock:
            for name in LAYERS:
                view, until = self._layers.get(name, (None, None))
                if view is None:
                    continue
                if until is None or now < until:
                    return view
                del self._layers[name]
        return None

    def dismiss(self, now: float | None = None) -> str | None:
        """Close what is shown now. Returns its layer, so the caller knows what to cancel."""
        now = time.monotonic() if now is None else now
        with self._lock:
            for name in LAYERS:
                view, until = self._layers.pop(name, (None, None))
                if view is not None and (until is None or now < until):
                    self._muted = self._muted or name == "work"
                    return name
        return None

    def observe(self, event: Event, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._observe(event.type, event.data, now)

    def _show(self, layer: str, kind: str, text: str, until: float | None = None) -> None:
        self._layers[layer] = (View(kind, text), until)

    def _drop(self, *layers: str) -> None:
        for name in layers:
            self._layers.pop(name, None)

    def _observe(self, type_: EventType, data: dict[str, Any], now: float) -> None:
        if self._muted:
            idle = type_ == EventType.STATE and data["state"] in (State.LISTENING, State.PAUSED)
            if type_ == EventType.COMMAND_DONE or idle:
                self._muted = False
                self._drop("hear", "work")
                return
            if type_ in (EventType.STATE, EventType.CONFIRM_REQUEST, EventType.CONFIRM_RESPONSE):
                return
        if type_ == EventType.WAKE:
            self._drop("flash")
            self._show("listen", "listening", "Listening…", now + self.max_listen_s)
        elif type_ == EventType.UTTERANCE:
            self._drop("listen")
            if data.get("speech", True):
                self._show("hear", "thinking", "Got it…", now + 30)
            else:
                self._show("flash", "error", "I didn't hear anything", now + 1.6)
        elif type_ == EventType.TRANSCRIPT:
            self._drop("hear")
            if data.get("text") and "work" not in self._layers and not self._muted:
                self._heard = data["text"]
                self._show("work", "thinking", self._quoted(), now + 60)
        elif type_ == EventType.STATE:
            state = data["state"]
            if state == State.THINKING:
                self._show("work", "thinking", data.get("detail") or self._quoted())
            elif state == State.ACTING:
                self._show("work", "acting", self._quoted())
            else:
                self._drop("work")
        elif type_ == EventType.CONFIRM_REQUEST:
            question = data.get("text") or "Go ahead?"
            self._show("work", "confirm", f"{question[:1].upper()}{question[1:]}   Enter = yes, Esc = no")
        elif type_ == EventType.CONFIRM_RESPONSE:
            self._show("work", "thinking", self._quoted())
        elif type_ == EventType.COMMAND_DONE:
            self._drop("hear", "work")
            kind, text, seconds = self._outcome(data)
            self._show("flash", kind, text, now + seconds)
        elif type_ == EventType.ERROR:
            self._drop("hear")
            self._show("flash", "error", data.get("text") or "Something went wrong", now + 2)

    def _quoted(self) -> str:
        return f"“{self._heard}”" if self._heard else "Working…"

    @staticmethod
    def _outcome(data: dict[str, Any]) -> tuple[str, str, float]:
        status, heard = data.get("status"), data.get("heard")
        if status == "done":
            return "done", "Done", 1.2
        if status == "cancelled":
            return "cancelled", "No answer, cancelled" if data.get("error") else "Cancelled", 1.6
        if status == "failed":
            return "error", f"Couldn't do “{heard}”", 2.8
        return "error", f"I can't do “{heard}”" if heard else "I didn't catch that", 2.4


# --- drawing -------------------------------------------------------------------

HEIGHT, MAX_WIDTH, ORB, PAD = 52, 520, 36, 8  # at 100% display scaling
COLOURS = {  # three blobs per state
    "listening": ((64, 200, 255), (140, 90, 255), (255, 90, 170)),
    "thinking": ((255, 190, 60), (255, 130, 50), (255, 220, 140)),
    "acting": ((60, 130, 255), (90, 200, 255), (110, 90, 255)),
    "confirm": ((255, 120, 60), (255, 190, 60), (255, 80, 110)),
    "done": ((60, 200, 110), (120, 230, 150), (40, 170, 140)),
    "cancelled": ((150, 150, 160), (190, 190, 200), (120, 120, 135)),
    "error": ((240, 70, 70), (255, 130, 90), (210, 50, 90)),
}


@lru_cache(maxsize=8)
def _font(px: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype("segoeui.ttf", px)
    except OSError:
        return ImageFont.load_default(px)


def _fit(text: str, font, width: float) -> str:
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


@lru_cache(maxsize=16)
def _pill(text: str, scale: float) -> np.ndarray:
    """Dark rounded background with the label; RGBA floats 0..1. Read-only (cached)."""
    from PIL import Image, ImageDraw

    s = lambda v: round(v * scale)  # noqa: E731
    font = _font(s(15))
    left = PAD + ORB + 10
    label = _fit(text, font, s(MAX_WIDTH - left - 20))
    w, h = s(left + 20) + math.ceil(font.getlength(label)), s(HEIGHT)
    big = Image.new("L", (w * 4, h * 4), 0)
    ImageDraw.Draw(big).rounded_rectangle((2, 2, w * 4 - 3, h * 4 - 3), radius=h * 2, fill=255)
    mask = big.resize((w, h), Image.LANCZOS).point(lambda v: v * 235 // 255)
    img = Image.new("RGBA", (w, h), (24, 24, 30, 0))
    img.putalpha(mask)
    text_layer = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    ImageDraw.Draw(text_layer).text((s(left), h / 2), label, font=font, fill=(245, 245, 250, 255), anchor="lm")
    out = np.asarray(Image.alpha_composite(img, text_layer), dtype=np.float32) / 255
    out.flags.writeable = False
    return out


@lru_cache(maxsize=4)
def _grid(size: int) -> tuple[np.ndarray, np.ndarray]:
    axis = (np.arange(size, dtype=np.float32) + 0.5) / size * 2 - 1
    return np.meshgrid(axis, axis)


def orb(kind: str, t: float, level: float, size: int) -> tuple[np.ndarray, np.ndarray]:
    """Glowing ball: (RGB size*size*3, alpha size*size), 0..1. `level` is your voice, 0..1."""
    x, y = _grid(size)
    beat = 0.03 * math.sin(t * 3)
    radius = min(0.96, 0.70 + beat + 0.26 * level)
    dist = np.hypot(x, y)
    alpha = np.clip((radius - dist) * size / 2 + 0.5, 0, 1)
    rgb = np.empty((size, size, 3), np.float32)
    rgb[:] = np.mean(COLOURS[kind], axis=0) / 255 * 0.55  # so the edges never go dark
    speed = {"thinking": 3.2, "acting": 3.2}.get(kind, 1.6)
    for i, colour in enumerate(COLOURS[kind]):
        a = t * speed * (1 if i % 2 == 0 else -0.8) + i * 2.1
        blob = np.exp(-((x - 0.38 * math.cos(a)) ** 2 + (y - 0.38 * math.sin(a)) ** 2) / 0.28)
        rgb += blob[..., None] * (np.array(colour, np.float32) / 255)
    rgb += (0.35 * np.exp(-(dist**2) / 0.06))[..., None]
    return np.clip(rgb, 0, 1), alpha


def render(view: View, t: float, level: float = 0.0, scale: float = 1.0) -> np.ndarray:
    """One frame as premultiplied BGRA bytes, the format UpdateLayeredWindow wants."""
    base = _pill(view.text, scale)
    rgb, alpha = base[..., :3] * base[..., 3:], base[..., 3].copy()  # premultiplied
    size = round(ORB * scale)
    top, left = (base.shape[0] - size) // 2, round(PAD * scale)
    o_rgb, o_a = orb(view.kind, t, level, size)
    area = (slice(top, top + size), slice(left, left + size))
    rgb[area] = o_rgb * o_a[..., None] + rgb[area] * (1 - o_a[..., None])
    alpha[area] = o_a + alpha[area] * (1 - o_a)
    out = np.empty((*alpha.shape, 4), np.uint8)
    out[..., :3] = (rgb[..., ::-1] * 255 + 0.5).astype(np.uint8)
    out[..., 3] = (alpha * 255 + 0.5).astype(np.uint8)
    return out


CLOSE = 22  # diameter of the × at 100% scaling


@lru_cache(maxsize=4)
def close_button(scale: float, hot: bool) -> np.ndarray:
    """The × as premultiplied BGRA; red while the pointer is on it."""
    from PIL import Image, ImageDraw

    size = round(CLOSE * scale)
    big = size * 4
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, big - 3, big - 3), fill=(220, 50, 50, 255) if hot else (74, 74, 84, 255),
              outline=(255, 255, 255, 70), width=max(1, big // 28))
    a, b = big * 0.34, big * 0.66
    for line in ((a, a, b, b), (a, b, b, a)):
        d.line(line, fill=(250, 250, 255, 255), width=max(2, big // 11))
    rgba = np.asarray(img.resize((size, size), Image.LANCZOS), np.float32)
    out = np.empty((size, size, 4), np.uint8)
    out[..., :3] = rgba[..., 2::-1] * (rgba[..., 3:] / 255)
    out[..., 3] = rgba[..., 3]
    return out


# --- the window ------------------------------------------------------------------

WS_POPUP = 0x80000000
WS_EX = 0x00080000 | 0x08000000 | 0x00000020 | 0x00000080 | 0x00000008
#       LAYERED      NOACTIVATE   TRANSPARENT  TOOLWINDOW   TOPMOST
WS_EX_TRANSPARENT = 0x20
SS_NOTIFY = 0x100  # a "Static" window ignores the mouse without it
WM_LBUTTONDOWN = 0x201
FPS = 30
FADE_S = 0.16


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_byte)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class _Win32:
    """Own DLL handles, so these argtypes don't leak into pynput or pyautogui."""

    def __init__(self) -> None:
        self.user32 = u = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = g = ctypes.WinDLL("gdi32", use_last_error=True)
        self.shcore = ctypes.WinDLL("shcore")
        P, I, H = ctypes.POINTER, ctypes.c_int, wintypes.HANDLE
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                      I, I, I, I, H, H, H, ctypes.c_void_p]
        u.CreateWindowExW.restype = H
        u.DestroyWindow.argtypes = [H]
        u.ShowWindow.argtypes = [H, I]
        u.GetForegroundWindow.restype = H
        u.GetCursorPos.argtypes = [P(wintypes.POINT)]
        u.MonitorFromWindow.argtypes, u.MonitorFromWindow.restype = [H, wintypes.DWORD], H
        u.GetMonitorInfoW.argtypes = [H, P(_MONITORINFO)]
        u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        u.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
        u.PeekMessageW.argtypes = [P(wintypes.MSG), H, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        u.DispatchMessageW.argtypes = [P(wintypes.MSG)]
        u.UpdateLayeredWindow.argtypes = [H, H, P(wintypes.POINT), P(wintypes.SIZE), H, P(wintypes.POINT),
                                          wintypes.DWORD, P(_BLENDFUNCTION), wintypes.DWORD]
        self.shcore.GetDpiForMonitor.argtypes = [H, I, P(wintypes.UINT), P(wintypes.UINT)]
        g.CreateCompatibleDC.argtypes, g.CreateCompatibleDC.restype = [H], H
        g.CreateDIBSection.argtypes = [H, P(_BITMAPINFOHEADER), wintypes.UINT, P(ctypes.c_void_p), H, wintypes.DWORD]
        g.CreateDIBSection.restype = H
        g.SelectObject.argtypes, g.SelectObject.restype = [H, H], H
        g.DeleteObject.argtypes = [H]
        g.DeleteDC.argtypes = [H]

    def animations_on(self) -> bool:
        on = wintypes.BOOL(True)
        self.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)  # SPI_GETCLIENTAREAANIMATION
        return bool(on.value)

    def screen(self) -> tuple[wintypes.RECT, float]:
        """Usable area and scaling of the monitor you are working on."""
        monitor = self.user32.MonitorFromWindow(self.user32.GetForegroundWindow(), 1)  # else the primary one
        info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        self.user32.GetMonitorInfoW(monitor, ctypes.byref(info))
        dx, dy = wintypes.UINT(96), wintypes.UINT(96)
        self.shcore.GetDpiForMonitor(monitor, 0, ctypes.byref(dx), ctypes.byref(dy))
        return info.rcWork, dx.value / 96

    def pointer(self) -> tuple[int, int]:
        p = wintypes.POINT(-1, -1)
        self.user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def create(self, clickable: bool = False) -> int:
        # "Static" is a built-in window class: nothing to register, no Python window procedure.
        ex, style = (WS_EX & ~WS_EX_TRANSPARENT, WS_POPUP | SS_NOTIFY) if clickable else (WS_EX, WS_POPUP)
        hwnd = self.user32.CreateWindowExW(ex, "Static", "", style, 0, 0, 1, 1, None, None, None, None)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        return hwnd

    def pump(self, button: int) -> bool:
        """Handle waiting window messages. True if `button` was clicked."""
        msg, clicked = wintypes.MSG(), False
        while self.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            clicked = clicked or (msg.hWnd == button and msg.message == WM_LBUTTONDOWN)
            self.user32.DispatchMessageW(ctypes.byref(msg))
        return clicked

    def paint(self, hwnd: int, frame: np.ndarray, x: int, y: int, opacity: float) -> None:
        h, w = frame.shape[:2]
        header = _BITMAPINFOHEADER(biSize=ctypes.sizeof(_BITMAPINFOHEADER), biWidth=w, biHeight=-h,
                                   biPlanes=1, biBitCount=32)
        bits = ctypes.c_void_p()
        dc = self.gdi32.CreateCompatibleDC(None)
        bitmap = self.gdi32.CreateDIBSection(dc, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        if not bitmap:
            self.gdi32.DeleteDC(dc)
            raise OSError("CreateDIBSection failed")
        old = self.gdi32.SelectObject(dc, bitmap)
        try:
            ctypes.memmove(bits, frame.ctypes.data, frame.nbytes)
            blend = _BLENDFUNCTION(0, 0, round(255 * opacity), 1)
            ok = self.user32.UpdateLayeredWindow(
                hwnd, None, ctypes.byref(wintypes.POINT(x, y)), ctypes.byref(wintypes.SIZE(w, h)),
                dc, ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), 2)
            if not ok:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.gdi32.SelectObject(dc, old)
            self.gdi32.DeleteObject(bitmap)
            self.gdi32.DeleteDC(dc)


class Overlay:
    def __init__(self, position: str = "bottom", max_listen_s: float = 12,
                 on_dismiss: Callable[[str], None] | None = None):
        """`on_dismiss(layer)` is called when × closed something (see OverlayModel.dismiss)."""
        self.position = position
        self.on_dismiss = on_dismiss
        self.model = OverlayModel(max_listen_s)
        self.hwnd: int | None = None  # set only while visible
        self.close_hwnd: int | None = None
        self._level = 0.0
        self._changed = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def observe(self, event: Event) -> None:
        self.model.observe(event)
        self._changed.set()

    def set_level(self, level: float) -> None:
        """Loudness of your voice now, 0..1: the ball grows with it."""
        self._level = min(1.0, level * 3)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="overlay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._changed.set()
        if self._thread is not None:
            self._thread.join(1)

    def _loop(self) -> None:
        try:
            win = _Win32()
            win.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per monitor: sharp text, this thread only
        except Exception:
            log.exception("overlay unavailable")
            return
        while True:
            self._changed.wait()  # idle: no window, no CPU
            self._changed.clear()
            if self._stop.is_set():
                return
            if self.model.view() is None:
                continue
            try:
                self._show(win)
            except Exception:  # the overlay is a nicety; voice control must go on
                log.exception("overlay failed")

    def _show(self, win: _Win32) -> None:
        """Draw until there is nothing left to show, then fade out."""
        area, scale = win.screen()
        moving = win.animations_on()
        hwnd, close = win.create(), win.create(clickable=True)
        self.hwnd, self.close_hwnd = hwnd, close
        try:
            started = last = time.perf_counter()
            opacity, level, shown, visible = 0.0, 0.0, None, False
            while not self._stop.is_set():
                now = time.perf_counter()
                view = self.model.view()
                shown = view or shown
                step = (now - last) / FADE_S
                opacity = min(1.0, opacity + step) if view else opacity - step
                last = now
                if opacity <= 0 and view is None:
                    return
                target = self._level if shown.kind == "listening" else 0.0
                level += (target - level) * 0.35
                frame = render(shown, now - started if moving else 0.0, level if moving else 0.0, scale)
                h, w = frame.shape[:2]
                margin = round(24 * scale)
                x = (area.left + area.right - w) // 2
                y = area.top + margin if self.position == "top" else area.bottom - h - margin
                size = round(CLOSE * scale)
                cx, cy = x + w - round(size * 0.72), y - round(size * 0.28)
                px, py = win.pointer()
                hot = cx <= px < cx + size and cy <= py < cy + size
                win.paint(hwnd, frame, x, y, max(0.0, opacity))
                win.paint(close, close_button(scale, hot), cx, cy, max(0.0, opacity))
                if not visible:  # only once painted, or it would flash black
                    win.user32.ShowWindow(hwnd, 8)  # SW_SHOWNA: show without activating
                    win.user32.ShowWindow(close, 8)
                    visible = True
                if win.pump(close):
                    self._dismiss()
                    if self.model.view() is None:
                        return  # gone at once, no fade
                time.sleep(max(0.0, 1 / FPS - (time.perf_counter() - now)))
        finally:
            self.hwnd = self.close_hwnd = None
            win.user32.DestroyWindow(close)
            win.user32.DestroyWindow(hwnd)

    def _dismiss(self) -> None:
        layer = self.model.dismiss()
        if layer and self.on_dismiss is not None:
            try:
                self.on_dismiss(layer)
            except Exception:
                log.exception("could not cancel")
