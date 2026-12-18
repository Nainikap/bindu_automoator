"""Tray icon (pystray).

The colour follows Bindu's state: green listening, amber thinking, blue
acting, grey paused, red when something is wrong (Ollama down, no mic).
The menu has pause/resume, confirm/cancel for a waiting plan, open log
folder and quit. Notifications are shown through the same icon.
"""

from __future__ import annotations

import logging
import os
from typing import Callable

from bindu.events import Event, EventType, State

log = logging.getLogger(__name__)

COLOURS = {
    State.LISTENING: (46, 160, 67),
    State.THINKING: (227, 160, 8),
    State.ACTING: (37, 99, 235),
    State.PAUSED: (140, 140, 140),
    "error": (220, 38, 38),
}


def make_icon(rgb: tuple[int, int, int], size: int = 64):
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, size - 4, size - 4), fill=rgb + (255,))
    d.ellipse((size * 0.38, size * 0.38, size * 0.62, size * 0.62), fill=(255, 255, 255, 255))  # the "bindu"
    return img


class Tray:
    def __init__(
        self,
        on_pause: Callable[[bool], None],
        on_quit: Callable[[], None],
        on_answer: Callable[[bool], None],
        log_folder: str,
    ):
        import pystray

        self._pystray = pystray
        self.on_pause = on_pause
        self.on_quit = on_quit
        self.on_answer = on_answer
        self.log_folder = log_folder
        self.state: State | str = State.LISTENING
        self.error: str | None = None
        self.paused = False
        self.confirm_pending = False
        self._icons = {k: make_icon(v) for k, v in COLOURS.items()}
        item, Menu = pystray.MenuItem, pystray.Menu
        menu = Menu(
            item(lambda _: self.status_text(), None, enabled=False),
            Menu.SEPARATOR,
            item("Run the waiting plan", lambda: self.on_answer(True), visible=lambda _: self.confirm_pending),
            item("Cancel the waiting plan", lambda: self.on_answer(False), visible=lambda _: self.confirm_pending),
            item("Pause listening", self._toggle_pause, checked=lambda _: self.paused),
            item("Open log folder", lambda: os.startfile(self.log_folder)),
            item("Quit Bindu", self._quit),
        )
        self.icon = pystray.Icon("Bindu", self._icons[State.LISTENING], "Bindu", menu)

    def status_text(self) -> str:
        if self.error:
            return f"Problem: {self.error}"[:120]
        return f"Bindu: {self.state.value if isinstance(self.state, State) else self.state}"

    def _refresh(self) -> None:
        key = "error" if self.error else (State.PAUSED if self.paused else self.state)
        self.icon.icon = self._icons.get(key, self._icons[State.LISTENING])
        self.icon.title = self.status_text()
        try:
            self.icon.update_menu()
        except Exception:
            pass

    def set_state(self, state: State) -> None:
        self.state = state
        self._refresh()

    def set_error(self, message: str | None) -> None:
        self.error = message
        self._refresh()

    def set_confirm_pending(self, pending: bool) -> None:
        self.confirm_pending = pending
        self._refresh()

    def notify(self, message: str, title: str = "Bindu") -> None:
        try:
            self.icon.remove_notification()
            self.icon.notify(message[:250], title[:60])
        except Exception:
            log.debug("notification failed", exc_info=True)

    def observe(self, event: Event) -> None:
        if event.type == EventType.STATE:
            self.set_state(event.data["state"])

    def _toggle_pause(self) -> None:
        self.paused = not self.paused
        self.on_pause(self.paused)
        self._refresh()

    def _quit(self) -> None:
        self.on_quit()
        self.icon.stop()

    def run(self, setup: Callable[[], None]) -> None:
        """Blocks the calling (main) thread; `setup` runs in a thread once the icon shows."""

        def _setup(icon) -> None:
            icon.visible = True
            setup()

        self.icon.run(setup=_setup)

    def stop(self) -> None:
        self.icon.stop()
