"""Confirmation for risky plans.

Shows the plan in a notification and waits for Enter (go) or Esc (cancel),
caught by the global keyboard hub so the keys don't reach the active app.
The tray menu can answer too. No answer within the timeout means cancel.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from bindu.brain.planner import ValidPlan, ValidStep
from bindu.events import EventType, notify
from bindu.ui import sounds

if TYPE_CHECKING:
    from bindu.ui.hotkeys import KeyboardHub
    from bindu.ui.tray import Tray

log = logging.getLogger(__name__)


def _question(step: ValidStep) -> str:
    if step.ability in ("open_installed_app", "open_app"):
        return f"open {step.args.name}?"
    if step.ability == "window":
        return f"{step.args.action} {step.args.app or 'the ACTIVE window'}?"
    return step.describe()


def describe(plan: ValidPlan) -> str:
    risky = ", ".join(map(_question, plan.risky))
    return f"{risky}  ({len(plan.steps)} step{'s' if len(plan.steps) != 1 else ''} in all)"


class KeyConfirmer:
    def __init__(self, hub: "KeyboardHub", tray: "Tray | None", timeout_s: float = 10):
        self.hub = hub
        self.tray = tray
        self.timeout_s = timeout_s

    def __call__(self, plan: ValidPlan) -> bool | None:
        text = describe(plan)
        notify(EventType.CONFIRM_REQUEST, plan=plan.as_dict(), text=", ".join(map(_question, plan.risky)))
        sounds.play("confirm")
        log.info("confirm %s: press Enter to go, Esc to cancel (%d s)", text, int(self.timeout_s))
        if self.tray is not None:
            self.tray.set_confirm_pending(True)
            self.tray.notify(f"{text}\nEnter = go, Esc = cancel ({int(self.timeout_s)} s)", "Bindu: confirm?")
        try:
            answer = self.hub.ask(self.timeout_s)
        finally:
            if self.tray is not None:
                self.tray.set_confirm_pending(False)
        notify(EventType.CONFIRM_RESPONSE, answer=answer)
        if answer is not True:
            sounds.play("cancel")
        return answer


class ConsoleConfirmer:
    """For --console mode: ask on the terminal."""

    def __call__(self, plan: ValidPlan) -> bool | None:
        reply = input(f"Confirm: {describe(plan)}  Run it? [y/N] ").strip().lower()
        return reply in ("y", "yes")
