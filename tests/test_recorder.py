"""VAD recorder logic with a fake voice detector (no microphone)."""

import numpy as np
import pytest

from bindu.audio.recorder import Recorder

SPEECH = np.full(1280, 1000, dtype=np.int16)
QUIET = np.zeros(1280, dtype=np.int16)


def rec(**kw):
    return Recorder(silence_ms=720, max_record_s=8, is_speech=lambda f: bool(f.any()), **kw)


def feed(r, frames):
    for f in frames:
        if r.feed(f):
            return True
    return False


def test_stops_after_silence():
    r = rec()
    assert not feed(r, [QUIET] * 3 + [SPEECH] * 10 + [QUIET] * 8)
    assert r.feed(QUIET)  # 9 x 80 ms = 720 ms of silence
    assert r.stop_reason == "silence" and r.has_speech
    # trailing silence trimmed to 200 ms
    assert len(r.audio()) == (3 + 10) * 1280 + 3200


def test_gives_up_without_speech():
    r = rec(no_speech_s=1.0)
    assert feed(r, [QUIET] * 20)
    assert r.stop_reason == "no_speech" and not r.has_speech


def test_hard_limit():
    r = Recorder(700, 1, is_speech=lambda f: True)
    assert feed(r, [SPEECH] * 20)
    assert r.stop_reason == "max_length" and r.elapsed_ms == 1040


def test_push_to_talk_ignores_silence_until_release():
    r = rec()
    r.start(hold=True)
    assert not feed(r, [SPEECH] * 5 + [QUIET] * 30)
    r.release()
    assert r.done and r.stop_reason == "released"
    assert len(r.audio()) == 35 * 1280


def test_webrtc_vad_runs():
    pytest.importorskip("webrtcvad")
    from bindu.audio.recorder import webrtc_vad

    assert webrtc_vad(3)(QUIET) is False


def test_wake_word_tail_does_not_end_the_recording():
    r = rec(no_speech_s=5.0, lead_in_ms=800)
    tail = [SPEECH] * 9  # "...vis" and the beep, 720 ms
    assert not feed(r, tail + [QUIET] * 30)  # 2.4 s to think
    assert not feed(r, [SPEECH] * 10 + [QUIET] * 8)
    assert r.feed(QUIET) and r.stop_reason == "silence"


def test_only_a_wake_word_tail_gives_up_but_keeps_the_audio():
    r = rec(no_speech_s=1.6, lead_in_ms=800)
    assert feed(r, [SPEECH] * 5 + [QUIET] * 30)
    assert r.stop_reason == "no_speech" and r.elapsed_ms == 1600
    assert r.has_speech  # may be a quick "mute": still transcribed
