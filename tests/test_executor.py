"""Executor tests in dry-run mode: no real key presses."""

import threading

from bindu.brain.planner import validate
from bindu.executor import Executor

ONE_OF_EACH = [
    {"ability": "open_app", "args": {"name": "notepad"}},
    {"ability": "open_url", "args": {"site": "youtube"}},
    {"ability": "web_search", "args": {"query": "lofi music", "engine": "youtube"}},
    {"ability": "press_keys", "args": {"keys": ["s", "ctrl"]}},
    {"ability": "type_text", "args": {"text": "milk, eggs, bread"}},
    {"ability": "scroll", "args": {"direction": "down", "amount": 3}},
    {"ability": "media", "args": {"action": "play_pause"}},
    {"ability": "set_volume", "args": {"change": 70}},
]


def plan(ctx, steps, reason=""):
    return validate({"steps": steps, "reason": reason}, ctx)


def test_every_ability_runs_in_dry_run(ctx, backend):
    result = Executor(ctx, step_delay_ms=0).run(plan(ctx, ONE_OF_EACH[:7] + [
        {"ability": "set_volume", "args": {"level": 40}}
    ]))
    assert result.status == "done", result
    names = [c[0] for c in backend.calls]
    assert names[:3] == ["start_app", "find_window", "focus_window"]
    assert ("hotkey", (("ctrl", "s"),)) in backend.calls  # modifiers sorted first
    assert ("open_url", ("https://www.youtube.com/results?search_query=lofi+music",)) in backend.calls
    assert ("set_volume", (40,)) in backend.calls


def test_wait_window_and_lock_run(ctx, backend):
    steps = [
        {"ability": "wait", "args": {"seconds": 0.2}},
        {"ability": "window", "args": {"action": "minimize"}},
        {"ability": "system", "args": {"action": "lock"}},
    ]
    assert Executor(ctx, 0).run(plan(ctx, steps)).status == "done"
    assert [c[0] for c in backend.calls] == ["sleep", "window_action", "system_action"]


def test_volume_change_is_clamped(ctx, backend):
    backend.volume = 90
    Executor(ctx, 0).run(plan(ctx, [{"ability": "set_volume", "args": {"change": 30}}]))
    assert backend.volume == 100


def test_stops_at_first_failure(ctx, backend):
    backend.fail_on = {"type_text"}
    steps = [
        {"ability": "media", "args": {"action": "mute"}},
        {"ability": "type_text", "args": {"text": "x"}},
        {"ability": "media", "args": {"action": "next"}},
    ]
    result = Executor(ctx, 0).run(plan(ctx, steps))
    assert result.status == "failed"
    assert [r.ok for r in result.results] == [True, False]
    assert "dry-run failure" in result.results[1].error


def test_panic_cancels_remaining_steps(ctx, backend):
    ex = Executor(ctx, step_delay_ms=2000)
    steps = [{"ability": "media", "args": {"action": "next"}}] * 3
    threading.Timer(0.2, ex.cancel).start()
    result = ex.run(plan(ctx, steps))
    assert result.status == "cancelled"
    assert len(result.results) == 1


def test_risky_plan_without_confirmer_is_cancelled(ctx, backend):
    result = Executor(ctx, 0).run(plan(ctx, [{"ability": "system", "args": {"action": "shutdown"}}]))
    assert result.status == "cancelled" and backend.calls == []


def test_risky_plan_runs_only_when_confirmed(ctx, backend):
    p = plan(ctx, [{"ability": "window", "args": {"action": "close"}}])
    assert Executor(ctx, 0, confirmer=lambda _p: None).run(p).status == "cancelled"
    assert Executor(ctx, 0, confirmer=lambda _p: False).run(p).status == "cancelled"
    assert backend.calls == []
    result = Executor(ctx, 0, confirmer=lambda _p: True).run(p)
    assert result.status == "done" and result.confirmed is True
    assert backend.calls == [("window_action", ("close",))]


def test_safe_plan_skips_confirmer(ctx):
    asked = []
    Executor(ctx, 0, confirmer=lambda p: asked.append(p)).run(
        plan(ctx, [{"ability": "media", "args": {"action": "mute"}}])
    )
    assert asked == []


def test_close_acts_on_the_named_app(ctx, backend):
    p = plan(ctx, [{"ability": "window", "args": {"action": "close", "app": "notepad"}}])
    backend.windows = {"Notepad": 42}
    assert Executor(ctx, 0, confirmer=lambda _p: True).run(p).status == "done"
    assert backend.calls[-1] == ("window_action", ("close", 42))

    backend.windows, backend.calls = {"Notepad": 0}, []
    result = Executor(ctx, 0, confirmer=lambda _p: True).run(p)
    assert result.status == "failed" and "no open notepad window" in result.results[0].error
    assert [c[0] for c in backend.calls] == ["find_app_window"]  # nothing else was closed


def test_unanswered_confirmation_says_why(ctx):
    p = plan(ctx, [{"ability": "window", "args": {"action": "close"}}])
    assert "nobody confirmed" in Executor(ctx, 0, confirmer=lambda _p: None).run(p).error
    assert Executor(ctx, 0, confirmer=lambda _p: False).run(p).error is None


def test_app_title_match():
    from bindu.abilities.backend import is_app_title

    assert is_app_title("Untitled - Notepad", "Notepad") and is_app_title("Calculator", "Calculator")
    assert not is_app_title("Notepad tips - Google Chrome", "Notepad")
    assert not is_app_title("Change password", "Word")


def test_window_belongs_to_app_whatever_its_title():
    from bindu.abilities.backend import owns_window

    spotify = r"shell:AppsFolder\C:\Users\me\AppData\Roaming\Spotify\Spotify.exe"
    assert owns_window("Spotify", spotify, r"C:\Users\me\AppData\Roaming\Spotify\Spotify.exe", None)
    assert not owns_window("Spotify", spotify, r"C:\Chrome\chrome.exe", None)  # a browser tab about Spotify
    assert owns_window("Postman", r"shell:AppsFolder\com.squirrel.Postman.Postman", r"C:\x\Postman.exe", None)
    assert owns_window("Notepad", "notepad.exe", r"C:\WINDOWS\notepad.exe", None)
    whatsapp = r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"
    assert owns_window("WhatsApp", whatsapp, r"C:\x\WhatsApp.Root.exe", "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App")
    assert not owns_window("WhatsApp", whatsapp, r"C:\x\Claude.exe", "Claude_pzs8sxrjxfjjc!Claude")
    # explorer.exe also owns the desktop and the taskbar
    assert not owns_window("File Explorer", "explorer.exe", r"C:\Windows\explorer.exe", None)
