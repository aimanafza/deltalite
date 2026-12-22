"""Human review: a person's verdict on a finding, kept beside the audit and shown openly in the report.

reviews/<audit_id>.json holds {"conflicts": {"<id>": {"verdict": "confirmed" | "not_a_conflict", "note": "..."}}}.
The model's own scores stay in the report; the review only changes how the finding is counted.
"""
from __future__ import annotations

import json
import os

from .config import ROOT

VERDICTS = ("confirmed", "not_a_conflict")


def load_reviews(audit_id: str, folder: str | None = None) -> dict[str, dict]:
    path = os.path.join(folder or os.path.join(ROOT, "reviews"), f"{audit_id}.json")
    if not os.path.exists(path):
        return {}
    with open(path) as fh:
        data = json.load(fh)
    return {str(k): v for k, v in data.get("conflicts", {}).items() if v.get("verdict") in VERDICTS}
