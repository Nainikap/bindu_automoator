"""Planner validation and golden-set tests. Filled in during Phase 3.

Validator cases to cover: unknown ability, text over 500 characters, 12 steps,
a blocked ability, an empty plan without a reason - all must be rejected.
"""

import pytest

pytestmark = pytest.mark.skip(reason="Phase 3: planner not written yet")


def test_rejects_unknown_ability(): ...


def test_rejects_too_many_steps(): ...


def test_rejects_long_type_text(): ...


def test_rejects_blocked_ability(): ...


def test_empty_plan_needs_reason(): ...
