"""Confidence triage: flagged, needs review, or dropped (dropped is still stored and viewable)."""
from __future__ import annotations

FLAGGED = "flagged"
REVIEW = "needs_review"
DROPPED = "dropped"


def triage(p: float, flag: float = 0.85, review: float = 0.40) -> str:
    """Above `flag` is flagged; from `review` to `flag` (inclusive) needs review; below `review` is dropped."""
    if p > flag:
        return FLAGGED
    if p >= review:
        return REVIEW
    return DROPPED
