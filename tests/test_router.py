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
