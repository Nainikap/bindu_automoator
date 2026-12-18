"""Event types and the shared in-process queue.

Every message is ``{"type": ..., "at": <time>, "data": {...}}``. The tray icon
listens to ``state`` events to change colour.
"""

from __future__ import annotations

import queue
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class EventType(str, Enum):
    WAKE = "wake"
    UTTERANCE = "utterance"  # recorded audio
    TRANSCRIPT = "transcript"  # text
    PLAN = "plan"
    CONFIRM_REQUEST = "confirm_request"
    CONFIRM_RESPONSE = "confirm_response"
    STEP_RESULT = "step_result"
    COMMAND_DONE = "command_done"
    STATE = "state"
    ERROR = "error"


class State(str, Enum):
    LISTENING = "listening"
    THINKING = "thinking"
    ACTING = "acting"
    PAUSED = "paused"


@dataclass(frozen=True)
class Event:
    type: EventType
    data: dict[str, Any] = field(default_factory=dict)
    at: float = field(default_factory=time.time)


bus: "queue.Queue[Event]" = queue.Queue()

# Light observers (tray icon, log) are called synchronously on every emit.
# They must be quick and must not raise; heavy work belongs on the bus consumer.
_observers: list[Callable[[Event], None]] = []


def subscribe(fn: Callable[[Event], None]) -> None:
    _observers.append(fn)


def unsubscribe(fn: Callable[[Event], None]) -> None:
    if fn in _observers:
        _observers.remove(fn)


def emit(type_: EventType, **data: Any) -> Event:
    """Put an event on the shared queue, tell observers, and return it."""
    event = Event(type_, data)
    bus.put(event)
    for fn in list(_observers):
        try:
            fn(event)
        except Exception:  # an observer must never break the pipeline
            pass
    return event


def notify(type_: EventType, **data: Any) -> Event:
    """Tell observers only (no queue). Used for state changes and results."""
    event = Event(type_, data)
    for fn in list(_observers):
        try:
            fn(event)
        except Exception:
            pass
    return event
