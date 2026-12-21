"""Plan validation and the LLM retry loop (with a fake LLM)."""

import json

import pytest

from bindu.brain import prompts
from bindu.brain.planner import PlanError, Planner, validate


def problems(ctx, raw):
    with pytest.raises(PlanError) as e:
        validate(raw, ctx)
    return " | ".join(e.value.problems)


def test_valid_plan(ctx):
    p = validate({"steps": [{"ability": "open_app", "args": {"name": "notepad"}}], "reason": ""}, ctx)
    assert p.steps[0].ability == "open_app" and p.risky == []


def test_rejects_unknown_ability(ctx):
    assert "unknown ability 'run_shell'" in problems(ctx, {"steps": [{"ability": "run_shell", "args": {}}]})


def test_rejects_too_many_steps(ctx):
    steps = [{"ability": "media", "args": {"action": "next"}}] * 12
    assert "12 steps" in problems(ctx, {"steps": steps})


def test_rejects_long_type_text(ctx):
    assert "500" in problems(ctx, {"steps": [{"ability": "type_text", "args": {"text": "a" * 501}}]})


def test_rejects_app_not_in_list(ctx):
    assert "'cmd' is not one of" in problems(ctx, {"steps": [{"ability": "open_app", "args": {"name": "cmd"}}]})


def test_rejects_windows_key(ctx):
    assert "not allowed" in problems(ctx, {"steps": [{"ability": "press_keys", "args": {"keys": ["win", "r"]}}]})


def test_rejects_out_of_range_and_extra_args(ctx):
    assert "less than or equal to 20" in problems(ctx, {"steps": [{"ability": "scroll", "args": {"direction": "up", "amount": 50}}]})
    assert "Extra inputs" in problems(ctx, {"steps": [{"ability": "media", "args": {"action": "mute", "x": 1}}]})


def test_volume_needs_exactly_one(ctx):
    assert "exactly one" in problems(ctx, {"steps": [{"ability": "set_volume", "args": {"level": 5, "change": 5}}]})


def test_rejects_blocked_ability(ctx, monkeypatch):
    from bindu.abilities import registry

    monkeypatch.setattr(registry.REGISTRY["media"], "risk", "blocked")
    assert "not allowed" in problems(ctx, {"steps": [{"ability": "media", "args": {"action": "mute"}}]})
    assert "media" not in [a.name for a in registry.offered()]


def test_empty_plan_needs_reason(ctx):
    assert "needs a reason" in problems(ctx, {"steps": [], "reason": ""})
    assert validate({"steps": [], "reason": "can't do that"}, ctx).steps == []


def test_bad_json(ctx):
    assert "not valid JSON" in problems(ctx, "{steps: ")


def test_risk_levels(ctx):
    p = validate({"steps": [
        {"ability": "system", "args": {"action": "lock"}},
        {"ability": "system", "args": {"action": "shutdown"}},
        {"ability": "press_keys", "args": {"keys": ["alt", "f4"]}},
    ]}, ctx)
    assert [s.risk for s in p.steps] == ["safe", "confirm", "confirm"]


class FakeLLM:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def chat(self, messages, schema):
        self.calls.append(list(messages))
        return self.answers.pop(0)


GOOD = json.dumps({"steps": [{"ability": "open_app", "args": {"name": "notepad"}}], "reason": ""})
BAD = json.dumps({"steps": [{"ability": "open_app", "args": {"name": "paint"}}], "reason": ""})


def test_planner_ok_first_try(ctx):
    out = Planner(FakeLLM(GOOD), ctx).plan("open notepad")
    assert out.status == "ok" and out.attempts == 1


def test_planner_retries_once_with_problems(ctx):
    llm = FakeLLM(BAD, GOOD)
    out = Planner(llm, ctx).plan("open notepad")
    assert out.status == "ok" and out.attempts == 2
    assert "'paint' is not one of" in llm.calls[1][-1]["content"]


def test_planner_rejects_after_two_bad_answers(ctx):
    out = Planner(FakeLLM(BAD, BAD), ctx).plan("open paint")
    assert out.status == "rejected" and out.plan is None


def test_planner_not_understood(ctx):
    out = Planner(FakeLLM('{"steps": [], "reason": "no ability for that"}'), ctx).plan("order pizza")
    assert out.status == "not_understood" and out.problems == ["no ability for that"]


def test_schema_and_prompt_cover_all_abilities(ctx):
    schema = prompts.plan_schema(ctx)
    names = [v["required"][0] for v in schema["properties"]["steps"]["items"]["anyOf"]]
    prompt = prompts.system_prompt(ctx)
    assert len(names) == 11
    for name in names:
        assert f"- {name}(" in prompt
    assert "notepad" in json.dumps(schema)
    assert "$ref" not in json.dumps(schema)


def test_prompt_examples_are_valid_plans(ctx):
    for _text, plan in prompts.EXAMPLES:
        validate(plan, ctx)


def test_compact_steps_are_accepted(ctx):
    p = validate({"steps": [{"open_app": {"name": "notepad"}}, {"type_text": {"text": "hi"}}]}, ctx)
    assert [s.ability for s in p.steps] == ["open_app", "type_text"]
    assert prompts.to_compact({"steps": [{"ability": "media", "args": {"action": "mute"}}], "reason": ""}) == {
        "steps": [{"media": {"action": "mute"}}]
    }


def test_golden_matcher_ignores_wait():
    from bindu.golden import steps_match

    exp = [{"ability": "open_app", "args": {"name": "notepad"}}, {"ability": "wait", "args": {"seconds": 1}},
           {"ability": "type_text", "args": {"text": "Milk, eggs, bread"}}]
    got = [{"ability": "open_app", "args": {"name": "notepad"}}, {"ability": "type_text", "args": {"text": "milk eggs bread"}}]
    assert steps_match(exp, got)
    assert not steps_match(exp, got[:1])
