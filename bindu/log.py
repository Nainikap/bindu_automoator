"""JSON Lines command log in `%LOCALAPPDATA%\Bindu\logs`.

One line per command (heard, route, plan, results, timing_ms, status); files
older than `privacy.log_days` are deleted.

Phase 6.
"""

from __future__ import annotations
