"""Runs a validated plan.

Steps run in order with `executor.step_delay_ms` between them, stopping at the
first failure. Risky steps wait for a confirmation (Enter / Esc, timeout
`executor.confirm_timeout_s` = cancel). "Jarvis stop" or the panic hotkey
cancels the remaining steps. Supports a dry-run mode for tests.

Phase 1 (confirmations in Phase 6).
"""

from __future__ import annotations
