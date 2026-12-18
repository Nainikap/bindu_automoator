"""Executor tests in dry-run mode (no real key presses). Filled in during Phase 1."""

import pytest

pytestmark = pytest.mark.skip(reason="Phase 1: executor not written yet")


def test_every_ability_runs_in_dry_run(): ...


def test_stops_at_first_failure(): ...


def test_panic_cancels_remaining_steps(): ...
