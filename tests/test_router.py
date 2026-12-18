"""Router tests: exact phrases take the fast path, the rest go to the LLM. Phase 2."""

import pytest

pytestmark = pytest.mark.skip(reason="Phase 2: router not written yet")


def test_exact_phrase_is_fast_path(): ...


def test_phrase_match_ignores_case_and_punctuation(): ...


def test_other_text_goes_to_llm(): ...
