"""Event types and the shared in-process queue.

Every message is ``{"type": ..., "at": <time>, "data": {...}}``. The tray icon
listens to ``state`` events to change colour.
"""

from __future__ import annotations

import queue
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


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


def emit(type_: EventType, **data: Any) -> Event:
    """Put an event on the shared queue and return it."""
    event = Event(type_, data)
    bus.put(event)
    return event
