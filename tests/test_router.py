"""Router: exact phrases take the fast path, the rest go to the LLM."""

from bindu.brain.router import Router, normalise


def test_normalise():
    assert normalise("Jarvis, Next page!") == "next page"
    assert normalise("hey jarvis please volume up please") == "volume up"
    assert normalise("  Open   Notepad. ") == "open notepad"
    assert normalise("jarvis") == "jarvis"


def test_every_command_phrase_is_valid(ctx, commands):
    router = Router(commands, ctx)
    assert len(router.fast) == len(commands)


def test_exact_phrase_is_fast_path(ctx, commands):
    r = Router(commands, ctx).route("Next page.")
    assert r.kind == "fast"
    assert r.plan.steps[0].ability == "press_keys"


def test_other_text_goes_to_llm(ctx, commands):
    r = Router(commands, ctx).route("open notepad and compose a poem")
    assert r.kind == "llm" and r.plan is None


def test_stop_and_empty(ctx, commands):
    router = Router(commands, ctx)
    assert router.route("Jarvis stop").kind == "stop"
    assert router.route("cancel.").kind == "stop"
    assert router.route(" ... ").kind == "empty"


def test_bad_command_is_reported(ctx):
    import pytest

    with pytest.raises(ValueError, match="explode"):
        Router({"boom": {"ability": "explode", "args": {}}}, ctx)


def _first(router, text):
    r = router.route(text)
    return r.kind, (r.plan.steps[0].describe() if r.plan else None)


def test_common_shapes_skip_the_llm(ctx, commands):
    router = Router(commands, ctx)
    assert _first(router, "open gmail") == ("fast", "open_url(site='gmail')")
    assert _first(router, "Jarvis, open notepad.") == ("fast", "open_app(name='notepad')")
    assert _first(router, "open file explorer") == ("fast", "open_app(name='explorer')")
    assert _first(router, "launch the calculator app") == ("fast", "open_app(name='calculator')")
    assert _first(router, "search youtube for lofi music") == ("fast", "web_search(query='lofi music', engine='youtube')")
    assert _first(router, "search for the best biryani recipe") == ("fast", "web_search(query='best biryani recipe', engine='google')")
    assert _first(router, "google the weather in pune") == ("fast", "web_search(query='weather in pune', engine='google')")
    assert _first(router, "set the volume to 30") == ("fast", "set_volume(level=30)")


def test_unknown_or_compound_goes_to_llm(ctx, commands):
    router = Router(commands, ctx)
    assert router.route("open paint").kind == "llm"
    assert router.route("open notepad and compose a poem").kind == "llm"
    assert router.route("set the volume to 300").kind == "llm"


def test_unlisted_app_is_looked_up_and_needs_confirmation(ctx, commands):
    from bindu.abilities.installed import InstalledApps

    ctx.installed = InstalledApps(lambda: {"ChatGPT": "gpt!App", "Spotify": "spotify.exe", "Notepad": "np!App"})
    router = Router(commands, ctx)
    for text in ("Open Chat GPT.", "open ChatGPT", "Open charge, GPT."):
        r = router.route(text)
        assert r.kind == "fast" and r.plan.risky
        assert r.plan.steps[0].describe() == "open_installed_app(name='ChatGPT')"
    assert router.route("open notepad").plan.risky == []  # listed: no question
    assert router.route("open photoshop").kind == "llm"


def test_close_names_the_app(ctx, commands):
    router = Router(commands, ctx)
    r = router.route("Close notepad.")
    assert r.kind == "fast" and not r.plan.risky
    assert router.route("close this window").plan.risky  # could be anything: asks
    assert r.plan.steps[0].describe() == "window(action='close', app='notepad')"
    assert _first(router, "minimize file explorer") == ("fast", "window(action='minimize', app='explorer')")
    assert router.route("close gmail").kind == "llm"  # a site, not a window


def _steps(router, text):
    r = router.route(text)
    return [s.describe() for s in r.plan.steps] if r.plan else r.kind


def test_several_simple_commands_skip_the_llm(ctx, commands):
    router = Router(commands, ctx)
    assert _steps(router, "Select everything and copy it.") == [
        "press_keys(keys=['ctrl', 'a'])", "press_keys(keys=['ctrl', 'c'])"]
    assert _steps(router, "open notepad and then type hello") == ["open_app(name='notepad')", "type_text(text='hello')"]
    assert _steps(router, "open youtube and search for cats") == ["web_search(query='cats', engine='youtube')"]
    assert [s.index for s in router.route("mute and next page").plan.steps] == [0, 1]
    # "and" may be part of the text, or one part is not simple
    for text in ("search for salt and pause", "type salt and pause", "open notepad and dance"):
        assert _steps(router, text) == "llm"


def test_misheard_listed_app_asks_but_a_short_name_does_not(ctx, commands):
    from bindu.abilities.installed import InstalledApps

    ctx.installed = InstalledApps(lambda: {"Notepad": "np", "Zoom Workplace": "zoom"})
    ctx.apps["zoom workplace"] = {"target": "z", "window": "Zoom Workplace"}
    router = Router(commands, ctx)
    p = router.route("open northpad").plan
    assert p.steps[0].describe() == "open_app(name='notepad')" and p.risky
    p = router.route("open zoom").plan
    assert p.steps[0].describe() == "open_app(name='zoom workplace')" and not p.risky
