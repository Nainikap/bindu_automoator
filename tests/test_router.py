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
    r = Router(commands, ctx).route("open notepad and type hello")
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
    assert router.route("open notepad and type hello").kind == "llm"
    assert router.route("set the volume to 300").kind == "llm"
