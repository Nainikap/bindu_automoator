"""Keyboard hub logic, fed with fake key events (no hook installed)."""

import threading
import time

import pytest

from bindu.ui.hotkeys import WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, KeyboardHub, parse_combo

CTRL, ALT, SPACE, J, ENTER, ESC, A = 0xA2, 0xA4, 0x20, 0x4A, 0x0D, 0x1B, 0x41


def wait_for(cond, timeout=1.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_parse_combo():
    assert parse_combo("Ctrl+Alt+J") == {"ctrl", "alt", "j"}
    with pytest.raises(ValueError):
        parse_combo("ctrl+banana")


def test_panic_hotkey_fires_and_swallows_last_key():
    hub, hits = KeyboardHub(), []
    hub.add_hotkey("ctrl+alt+j", lambda: hits.append(1))
    assert hub.handle(WM_KEYDOWN, CTRL) is False
    assert hub.handle(WM_SYSKEYDOWN, ALT) is False
    assert hub.handle(WM_SYSKEYDOWN, J) is True
    assert hub.handle(WM_KEYUP, J) is True
    assert hub.handle(WM_KEYUP, ALT) is False
    assert wait_for(lambda: hits == [1])


def test_plain_typing_is_untouched():
    hub, hits = KeyboardHub(), []
    hub.add_hotkey("ctrl+alt+j", lambda: hits.append(1))
    assert hub.handle(WM_KEYDOWN, J) is False
    assert hub.handle(WM_KEYUP, J) is False
    assert hits == []


def test_injected_keys_are_ignored():
    hub, hits = KeyboardHub(), []
    hub.add_hotkey("ctrl+alt+j", lambda: hits.append(1))
    for vk in (CTRL, ALT, J):
        assert hub.handle(WM_KEYDOWN, vk, injected=True) is False
    time.sleep(0.05)
    assert hits == []


def test_push_to_talk_hold():
    hub, events = KeyboardHub(), []
    hub.add_hold("ctrl+alt+space", lambda: events.append("start"), lambda: events.append("end"))
    hub.handle(WM_KEYDOWN, CTRL)
    hub.handle(WM_SYSKEYDOWN, ALT)
    assert hub.handle(WM_SYSKEYDOWN, SPACE) is True
    hub.handle(WM_SYSKEYDOWN, SPACE)  # auto-repeat: no second start
    assert wait_for(lambda: events == ["start"])
    hub.handle(WM_KEYUP, SPACE)
    assert wait_for(lambda: events == ["start", "end"])


@pytest.mark.parametrize("vk,expected", [(ENTER, True), (ESC, False)])
def test_confirm_with_enter_or_esc(vk, expected):
    hub, out = KeyboardHub(), []
    t = threading.Thread(target=lambda: out.append(hub.ask(2)))
    t.start()
    assert wait_for(lambda: hub._confirm_event is not None)
    assert hub.handle(WM_KEYDOWN, A) is False  # other keys pass through
    assert hub.handle(WM_KEYDOWN, vk) is True
    assert hub.handle(WM_KEYUP, vk) is True
    t.join()
    assert out == [expected]
    assert hub.handle(WM_KEYDOWN, ENTER) is False  # no confirmation pending any more


def test_confirm_times_out():
    assert KeyboardHub().ask(0.1) is None
