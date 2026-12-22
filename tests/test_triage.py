import os

from delta_lite.config import Config
from delta_lite.triage import DROPPED, FLAGGED, REVIEW, triage


def test_default_thresholds():
    assert triage(0.95) == FLAGGED
    assert triage(0.851) == FLAGGED
    assert triage(0.85) == REVIEW  # "above 0.85" is flagged; 0.85 itself needs review
    assert triage(0.40) == REVIEW
    assert triage(0.399) == DROPPED
    assert triage(0.0) == DROPPED


def test_thresholds_come_from_config(monkeypatch):
    monkeypatch.setenv("FLAG_THRESHOLD", "0.9")
    monkeypatch.setenv("REVIEW_THRESHOLD", "0.5")
    c = Config()
    assert triage(0.88, c.flag_threshold, c.review_threshold) == REVIEW
    assert triage(0.45, c.flag_threshold, c.review_threshold) == DROPPED
