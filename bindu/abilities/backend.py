"""The only code that actually touches Windows.

Abilities never call pyautogui or the Win32 API directly; they call a backend.
`WindowsBackend` does the real thing; `DryRunBackend` records what would have
happened, so every ability can be tested without moving a key.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
import subprocess
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol


class Backend(Protocol):
    def start_app(self, target: str) -> None: ...
    def find_window(self, title_part: str) -> int | None: ...
    def find_app_window(self, app_title: str, target: str = "") -> int | None: ...
    def focus_window(self, hwnd: int) -> bool: ...
    def open_url(self, url: str) -> None: ...
    def hotkey(self, keys: list[str]) -> None: ...
    def type_text(self, text: str) -> None: ...
    def scroll(self, direction: str, amount: int) -> None: ...
    def media_key(self, action: str) -> None: ...
    def get_volume(self) -> int: ...
    def set_volume(self, level: int) -> None: ...
    def window_action(self, action: str, hwnd: int | None = None) -> None: ...
    def system_action(self, action: str) -> None: ...
    def sleep(self, seconds: float, cancel: threading.Event | None = None) -> None: ...


@dataclass
class DryRunBackend:
    """Logs every call instead of doing it. `calls` is a list of (name, args)."""

    calls: list[tuple[str, tuple[Any, ...]]] = field(default_factory=list)
    volume: int = 50
    windows: dict[str, int] = field(default_factory=dict)
    fail_on: set[str] = field(default_factory=set)

    def _record(self, name: str, *args: Any) -> None:
        if name in self.fail_on:
            raise RuntimeError(f"dry-run failure in {name}")
        self.calls.append((name, args))

    def start_app(self, target: str) -> None:
        self._record("start_app", target)

    def find_window(self, title_part: str) -> int | None:
        self._record("find_window", title_part)
        return self.windows.get(title_part, 1)

    def find_app_window(self, app_title: str, target: str = "") -> int | None:
        self._record("find_app_window", app_title)
        return self.windows.get(app_title, 1)

    def focus_window(self, hwnd: int) -> bool:
        self._record("focus_window", hwnd)
        return True

    def open_url(self, url: str) -> None:
        self._record("open_url", url)

    def hotkey(self, keys: list[str]) -> None:
        self._record("hotkey", tuple(keys))

    def type_text(self, text: str) -> None:
        self._record("type_text", text)

    def scroll(self, direction: str, amount: int) -> None:
        self._record("scroll", direction, amount)

    def media_key(self, action: str) -> None:
        self._record("media_key", action)

    def get_volume(self) -> int:
        return self.volume

    def set_volume(self, level: int) -> None:
        self._record("set_volume", level)
        self.volume = level

    def window_action(self, action: str, hwnd: int | None = None) -> None:
        self._record("window_action", action, *([hwnd] if hwnd else []))

    def system_action(self, action: str) -> None:
        self._record("system_action", action)

    def sleep(self, seconds: float, cancel: threading.Event | None = None) -> None:
        self._record("sleep", seconds)


# --- Real Windows backend ----------------------------------------------------

_MEDIA_KEYS = {
    "play_pause": "playpause",
    "next": "nexttrack",
    "previous": "prevtrack",
    "mute": "volumemute",
}

_SW_MINIMIZE = 6
_SW_MAXIMIZE = 3
_SW_RESTORE = 9
_WM_CLOSE = 0x0010
_WHEEL_DELTA = 120


def is_app_title(title: str, app_title: str) -> bool:
    """True for "Notepad" and "list.txt - Notepad", not for "Notepad tips - Google Chrome"."""
    return re.search(rf"(?:^|[-\u2013\u2014] ){re.escape(app_title)}$", title.strip(), re.IGNORECASE) is not None


def owns_window(app_title: str, target: str, exe: str, app_id: str | None) -> bool:
    """Whether the program behind a window is the app that `target` starts.

    Titles are not enough: Spotify's is "Spotify Premium", or the current song.
    `exe` is the program's path, `app_id` its Store app id (None for desktop apps).
    """
    target = target.removeprefix("shell:AppsFolder\\").lower()
    if app_id:
        return app_id.lower() == target
    program = exe.lower().rsplit("\\", 1)[-1]
    if program in ("", "explorer.exe", "applicationframehost.exe"):  # also own the desktop / other apps' windows
        return False
    return program == target.rsplit("\\", 1)[-1] or program == app_title.lower().replace(" ", "") + ".exe"


def _program_of(user32: Any, hwnd: int) -> tuple[str, str | None]:
    """(path of the program, Store app id or None) for a window; ("", None) if Windows won't say."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return "", None
    try:
        process = wintypes.HANDLE(handle)
        path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
        app_id, length = ctypes.create_unicode_buffer(256), ctypes.c_uint32(256)
        packaged = kernel32.GetApplicationUserModelId(process, ctypes.byref(length), app_id) == 0
        return path.value, app_id.value if packaged else None
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


def _user32_with_types():
    """user32 with argtypes set, so 64-bit window handles are passed intact."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    HWND = wintypes.HWND
    user32.IsWindowVisible.argtypes = [HWND]
    user32.IsIconic.argtypes = [HWND]
    user32.GetWindowTextLengthW.argtypes = [HWND]
    user32.GetWindowTextW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [HWND]
    user32.PostMessageW.argtypes = [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetForegroundWindow.restype = HWND
    return user32


class WindowsBackend:
    """Real keyboard, mouse, window and volume control for the logged-on user."""

    def __init__(self) -> None:
        import pyautogui  # imported here so tests and dry runs don't need a desktop

        pyautogui.FAILSAFE = True  # mouse to a screen corner aborts
        pyautogui.PAUSE = 0.02
        self._gui = pyautogui
        self._user32 = _user32_with_types()
        self._keyboard = None

    # apps and windows
    def start_app(self, target: str) -> None:
        os.startfile(target)  # noqa: S606 - target comes from apps.yaml only

    def find_window(self, title_part: str) -> int | None:
        needle = title_part.lower()
        return self._find(lambda _hwnd, title: needle in title.lower())

    def find_app_window(self, app_title: str, target: str = "") -> int | None:
        """Stricter than find_window: closing the wrong window would lose work.

        Goes by the program that owns the window, then by an exact app title.
        """
        return (self._find(lambda hwnd, _title: owns_window(app_title, target, *_program_of(self._user32, hwnd)))
                or self._find(lambda _hwnd, title: is_app_title(title, app_title)))

    def _find(self, matches: Callable[[int, str], bool]) -> int | None:
        """The topmost visible window with a title that matches."""
        found: list[int] = []
        user32 = self._user32

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if matches(hwnd, buf.value):
                found.append(hwnd)
                return False
            return True

        user32.EnumWindows(callback, 0)
        return found[0] if found else None

    def focus_window(self, hwnd: int) -> bool:
        user32 = self._user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, _SW_RESTORE)
        # Windows only lets the foreground process change focus; a lone Alt
        # press counts as user input and lifts that lock.
        self._gui.press("alt")
        return bool(user32.SetForegroundWindow(hwnd))

    def open_url(self, url: str) -> None:
        webbrowser.open(url)

    # keyboard and mouse
    def hotkey(self, keys: list[str]) -> None:
        if len(keys) == 1:
            self._gui.press(keys[0])
        else:
            self._gui.hotkey(*keys)

    def type_text(self, text: str) -> None:
        # pynput types any Unicode character; pyautogui only types ASCII.
        if self._keyboard is None:
            from pynput.keyboard import Controller

            self._keyboard = Controller()
        self._keyboard.type(text)

    def scroll(self, direction: str, amount: int) -> None:
        if direction in ("up", "down"):
            clicks = amount if direction == "up" else -amount
            self._gui.scroll(clicks * _WHEEL_DELTA)
        else:
            clicks = amount if direction == "right" else -amount
            self._gui.hscroll(clicks * _WHEEL_DELTA)

    def media_key(self, action: str) -> None:
        self._gui.press(_MEDIA_KEYS[action])

    # volume
    def _endpoint(self):
        from pycaw.pycaw import AudioUtilities

        speakers = AudioUtilities.GetSpeakers()
        endpoint = getattr(speakers, "EndpointVolume", None)
        if endpoint is not None:  # pycaw >= 20240316
            return endpoint
        from comtypes import CLSCTX_ALL, cast, POINTER
        from pycaw.pycaw import IAudioEndpointVolume

        interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))

    def get_volume(self) -> int:
        return round(self._endpoint().GetMasterVolumeLevelScalar() * 100)

    def set_volume(self, level: int) -> None:
        endpoint = self._endpoint()
        if level > 0:
            endpoint.SetMute(0, None)
        endpoint.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100, None)

    # windows
    def window_action(self, action: str, hwnd: int | None = None) -> None:
        user32 = self._user32
        if action == "switch":
            self._gui.hotkey("alt", "tab")
        elif action == "show_desktop":
            self._gui.hotkey("win", "d")
        else:
            hwnd = hwnd or user32.GetForegroundWindow()
            if not hwnd:
                raise RuntimeError("no active window")
            if action == "minimize":
                user32.ShowWindow(hwnd, _SW_MINIMIZE)
            elif action == "maximize":
                user32.ShowWindow(hwnd, _SW_MAXIMIZE)
            elif action == "close":
                user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
            else:
                raise ValueError(action)

    def system_action(self, action: str) -> None:
        if action == "lock":
            self._user32.LockWorkStation()
        elif action == "sleep":
            ctypes.windll.powrprof.SetSuspendState(False, False, False)
        elif action == "shutdown":
            subprocess.run(["shutdown", "/s", "/t", "0"], check=True)
        elif action == "restart":
            subprocess.run(["shutdown", "/r", "/t", "0"], check=True)
        else:
            raise ValueError(action)

    def sleep(self, seconds: float, cancel: threading.Event | None = None) -> None:
        if cancel is None:
            time.sleep(seconds)
        else:
            cancel.wait(seconds)
