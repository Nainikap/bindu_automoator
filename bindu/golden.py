"""Scores the LLM planner on tests/commands_golden.yaml (needs Ollama and the model).

A case passes when the plan has the same abilities in the same order and the
same arguments, except that `wait` seconds may differ and `type_text` is
compared without case or punctuation. Phase 3 target: 27 of 30, each < 5 s.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import yaml

GOLDEN = Path(__file__).resolve().parent.parent / "tests" / "commands_golden.yaml"


def _norm_text(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", t.lower())).strip()


def steps_match(expected: list[dict[str, Any]], got: list[dict[str, Any]]) -> bool:
    if [s["ability"] for s in expected] != [s["ability"] for s in got]:
        return False
    for e, g in zip(expected, got):
        ea, ga = dict(e.get("args", {})), dict(g.get("args", {}))
        if e["ability"] == "wait":
            continue
        if e["ability"] == "type_text":
            if _norm_text(ea.get("text", "")) != _norm_text(ga.get("text", "")):
                return False
            continue
        if e["ability"] == "web_search":
            ea.setdefault("engine", "google")
            ga.setdefault("engine", "google")
            if _norm_text(ea["query"]) != _norm_text(ga.get("query", "")) or ea["engine"] != ga["engine"]:
                return False
            continue
        if e["ability"] == "press_keys":
            if sorted(ea["keys"]) != sorted(ga.get("keys", [])):
                return False
            continue
        if e["ability"] == "scroll":
            ea.pop("amount", None)  # "a lot" vs "a bit" is a judgement call
            ga.pop("amount", None)
        if ea != ga:
            return False
    return True


def run_golden(config, path: Path = GOLDEN) -> int:
    from bindu.abilities.backend import DryRunBackend
    from bindu.abilities.registry import Context, load_all
    from bindu.brain.llm_client import LLMError, OllamaClient
    from bindu.brain.planner import Planner
    from bindu.config import load_apps, load_sites

    load_all()
    sites, search = load_sites()
    ctx = Context(DryRunBackend(), load_apps(), sites, search)
    client = OllamaClient(config.llm)
    try:
        client.check()
        print(f"Warming up {config.llm.model}...")
        client.warm_up()
    except LLMError as e:
        print(f"LLM not ready: {e}")
        return 2
    planner = Planner(client, ctx, config.llm.max_steps)
    cases = yaml.safe_load(path.read_text(encoding="utf-8"))
    passed, slow, times = 0, 0, []
    for case in cases:
        t0 = time.perf_counter()
        try:
            outcome = planner.plan(case["say"])
            got = outcome.plan.as_dict()["steps"] if outcome.plan else None
        except LLMError as e:
            outcome, got = None, None
            print(f"  ERROR {e}")
        secs = time.perf_counter() - t0
        times.append(secs)
        ok = got is not None and steps_match(case["plan"], got)
        if not case["plan"]:  # expected "not understood"
            ok = outcome is not None and outcome.status in ("not_understood", "rejected")
        passed += ok
        slow += secs > 5
        print(f"{'PASS' if ok else 'FAIL'} {secs:4.1f}s  {case['say']}")
        if not ok:
            print(f"      expected {case['plan']}\n      got      {got}"
                  + (f" ({outcome.status}: {outcome.problems})" if outcome and outcome.status != 'ok' else ""))
    n = len(cases)
    print(f"\n{passed}/{n} passed, {slow} slower than 5 s, median {sorted(times)[n // 2]:.1f} s")
    return 0 if passed >= n * 0.9 and slow == 0 else 1
