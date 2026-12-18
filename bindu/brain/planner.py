"""Plan schema and validation.

Rules: 0..`llm.max_steps` steps; every ability exists in the registry and is
not blocked; args match the ability's parameters; an empty plan must carry a
reason. An invalid plan is retried once, then dropped with an error beep.

Phase 3.
"""

from __future__ import annotations
