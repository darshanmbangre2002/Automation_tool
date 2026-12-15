"""Ranked multi-candidate locator engine and element fingerprints."""

from autotestai.locators.engine import (
    STRATEGY_RANKS,
    build_candidates_for_raw_element,
    extract_elements_from_target,
    is_stable_identifier,
    playwright_locator_for_candidate,
    score_candidate_uniqueness,
)

__all__ = [
    "STRATEGY_RANKS",
    "build_candidates_for_raw_element",
    "extract_elements_from_target",
    "is_stable_identifier",
    "playwright_locator_for_candidate",
    "score_candidate_uniqueness",
]
