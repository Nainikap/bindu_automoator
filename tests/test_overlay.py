import sys
import time

import pytest

from bindu.events import Event, EventType, State
from bindu.ui.overlay import COLOURS, Overlay, OverlayModel, View, render


@pytest.fixture
def play():
    model = OverlayModel(max_listen_s=12)

    def _play(type_, at=0.0, **data):
        model.observe(Event(type_, data), now=at)
        return model.view(now=at)

    _play.model = model
    return _play


def test_a_command_from_wake_word_to_done(play):
    assert play.model.view(0) is None
    assert play(EventType.WAKE).kind == "listening"
    assert play(EventType.UTTERANCE, speech=True).kind == "thinking"
    assert play(EventType.TRANSCRIPT, text="open notepad").text == "“open notepad”"
    assert play(EventType.STATE, state=State.THINKING, detail="Waking up…").text == "Waking up…"
    assert play(EventType.STATE, state=State.ACTING).kind == "acting"
    assert play(EventType.COMMAND_DONE, status="done", heard="open notepad").kind == "done"
    play(EventType.STATE, state=State.LISTENING)
    assert play.model.view(1.0).kind == "done"  # stays readable for a moment
    assert play.model.view(1.3) is None


def test_listening_ends_by_itself(play):
    play(EventType.WAKE)
    assert play.model.view(11.9) and play.model.view(12.1) is None


def test_nothing_said(play):
    play(EventType.WAKE)
    assert play(EventType.UTTERANCE, speech=False).kind == "error"
    assert play.model.view(5) is None


def test_speaking_during_a_command_brings_the_command_back(play):
    play(EventType.TRANSCRIPT, text="long one")
    play(EventType.STATE, state=State.ACTING)
    assert play(EventType.WAKE).kind == "listening"
    play(EventType.UTTERANCE, speech=True)
    play(EventType.TRANSCRIPT, text="next page")
    assert play(EventType.ERROR, text="Still working").text == "Still working"
    assert play.model.view(3) == View("acting", "“long one”")


def test_confirmation_is_shown_until_answered(play):
    view = play(EventType.CONFIRM_REQUEST, text="close Claude?")
    assert view.kind == "confirm" and view.text.startswith("Close Claude?") and "Enter" in view.text
    assert play.model.view(9).kind == "confirm"
    assert play(EventType.COMMAND_DONE, status="cancelled", error="nobody confirmed").text == "No answer, cancelled"


@pytest.mark.parametrize("status,heard,kind", [
    ("failed", "open x", "error"), ("rejected", "order a pizza", "error"),
    ("not_understood", "", "error"), ("cancelled", "stop", "cancelled"),
])
def test_outcomes(play, status, heard, kind):
    assert play(EventType.COMMAND_DONE, status=status, heard=heard).kind == kind


@pytest.mark.parametrize("kind", COLOURS)
@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_frames_are_premultiplied(kind, scale):
    frame = render(View(kind, "a very long label " * 20), 1.3, 0.5, scale)
    assert frame.shape[0] == 52 * scale and frame.shape[1] <= 521 * scale and frame.shape[2] == 4
    assert (frame[..., :3].max(axis=2) <= frame[..., 3].astype(int) + 1).all()
    assert frame[0, 0, 3] == 0 and frame[..., 3].max() == 255  # clear corner, solid ball


@pytest.mark.skipif(sys.platform != "win32", reason="real window")
def test_real_window_never_takes_focus_and_goes_away():
    import ctypes

    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.IsWindow.argtypes = user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    overlay = Overlay()
    overlay.start()
    overlay.observe(Event(EventType.COMMAND_DONE, {"status": "done"}))
    end = time.monotonic() + 3
    while overlay.hwnd is None and time.monotonic() < end:
        time.sleep(0.01)
    hwnd = overlay.hwnd
    assert hwnd
    style = user32.GetWindowLongW(hwnd, -20)
    assert style & 0x08000000 and style & 0x20 and style & 0x8  # no-activate, click-through, topmost
    seen, visible = set(), False
    while overlay.hwnd is not None and time.monotonic() < end:
        seen.add(user32.GetForegroundWindow())
        visible = visible or bool(user32.IsWindowVisible(hwnd))
        time.sleep(0.02)
    assert visible and hwnd not in seen
    assert overlay.hwnd is None and not user32.IsWindow(hwnd)
    overlay.stop()


def test_x_closes_listening_but_not_the_command_underneath(play):
    play(EventType.TRANSCRIPT, text="long one")
    play(EventType.STATE, state=State.ACTING)
    play(EventType.WAKE)
    assert play.model.dismiss(1) == "listen"
    assert play.model.view(1).kind == "acting"


def test_x_on_a_command_stays_closed_until_the_next_one(play):
    play(EventType.TRANSCRIPT, text="long one")
    assert play.model.dismiss(1) == "work"
    assert play(EventType.STATE, 2, state=State.THINKING) is None
    assert play(EventType.CONFIRM_REQUEST, 2, text="close Claude?") is None
    assert play(EventType.COMMAND_DONE, 3, status="cancelled") is None
    play(EventType.STATE, 3, state=State.LISTENING)
    assert play(EventType.WAKE, 4).kind == "listening"
    assert play(EventType.TRANSCRIPT, 4, text="next page") is not None
    play(EventType.UTTERANCE, 4, speech=True)
    assert play(EventType.COMMAND_DONE, 5, status="done").kind == "done"


def test_x_with_nothing_shown(play):
    assert play.model.dismiss(0) is None


@pytest.mark.skipif(sys.platform != "win32", reason="real window")
def test_clicking_x_closes_the_real_window_at_once():
    import ctypes

    user32 = ctypes.WinDLL("user32")
    user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    closed = []
    overlay = Overlay(on_dismiss=closed.append)
    overlay.start()
    overlay.observe(Event(EventType.WAKE))
    end = time.monotonic() + 3
    while overlay.close_hwnd is None and time.monotonic() < end:
        time.sleep(0.01)
    time.sleep(0.2)
    user32.PostMessageW(overlay.close_hwnd, 0x201, 1, 0)
    clicked = time.monotonic()
    while overlay.hwnd is not None and time.monotonic() < end:
        time.sleep(0.005)
    assert closed == ["listen"] and time.monotonic() - clicked < 0.15
    overlay.stop()
