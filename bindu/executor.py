"""Runs a validated plan.

Steps run in order with `step_delay_ms` between them and the run stops at the
first failure. If any step is risky the whole plan is shown for confirmation
first; no answer (or no way to ask) means cancel. `cancel()` - from the panic
hotkey or "Jarvis stop" - stops the remaining steps.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Callable

from bindu.abilities import registry
from bindu.abilities.registry import AbilityError, Context
from bindu.brain.planner import ValidPlan
from bindu.events import EventType, State, notify

log = logging.getLogger(__name__)

# Returns True to go ahead, False to cancel, None when nobody answered in time.
Confirmer = Callable[[ValidPlan], "bool | None"]


@dataclass
class StepResult:
    step: int
    ability: str
    ok: bool
    ms: int
    detail: str | None = None
    error: str | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class ExecResult:
    status: str  # done | failed | cancelled
    results: list[StepResult] = field(default_factory=list)
    confirmed: bool | None = None
    ms: int = 0
    error: str | None = None


class Executor:
    def __init__(self, ctx: Context, step_delay_ms: int = 300, confirmer: Confirmer | None = None):
        self.ctx = ctx
        self.step_delay = step_delay_ms / 1000
        self.confirmer = confirmer
        self._lock = threading.Lock()

    @property
    def busy(self) -> bool:
        return self._lock.locked()

    def cancel(self) -> None:
        self.ctx.cancel.set()

    def run(self, plan: ValidPlan) -> ExecResult:
        with self._lock:
            self.ctx.cancel.clear()
            started = time.perf_counter()
            result = self._run(plan)
            result.ms = int((time.perf_counter() - started) * 1000)
            return result

    def _run(self, plan: ValidPlan) -> ExecResult:
        confirmed: bool | None = None
        if plan.risky:
            if self.confirmer is None:
                log.warning("risky plan and no way to confirm: cancelled")
                return ExecResult("cancelled", confirmed=False)
            answer = self.confirmer(plan)
            confirmed = answer is True
            if not confirmed or self.ctx.cancel.is_set():
                error = "nobody confirmed in time (Enter = go, Esc = cancel)" if answer is None else None
                return ExecResult("cancelled", confirmed=confirmed, error=error)

        notify(EventType.STATE, state=State.ACTING)
        results: list[StepResult] = []
        for n, step in enumerate(plan.steps):
            if self.ctx.cancel.is_set():
                return ExecResult("cancelled", results, confirmed)
            if n and self.step_delay and self.ctx.cancel.wait(self.step_delay):
                return ExecResult("cancelled", results, confirmed)

            ability = registry.get(step.ability)
            t0 = time.perf_counter()
            try:
                detail = ability.func(self.ctx, step.args)
                res = StepResult(n, step.ability, True, _ms(t0), detail=detail or None)
            except AbilityError as e:
                res = StepResult(n, step.ability, False, _ms(t0), error=str(e))
            except Exception as e:  # pyautogui fail-safe, COM errors, ...
                log.exception("step %d (%s) crashed", n, step.ability)
                res = StepResult(n, step.ability, False, _ms(t0), error=f"{type(e).__name__}: {e}")
            results.append(res)
            notify(EventType.STEP_RESULT, **res.as_dict())
            if not res.ok:
                return ExecResult("failed", results, confirmed)

        if self.ctx.cancel.is_set():
            return ExecResult("cancelled", results, confirmed)
        return ExecResult("done", results, confirmed)


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)
