"""Step 5, Stale facts: code flags suspects, Drex decides."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from .questions import STALE_QUESTIONS, option_probabilities

YEAR_RE = re.compile(r"\b(20\d{2}|19\d{2})\b")
PROMO_RE = re.compile(
    r"(limited[- ]time|promo(?:tion)?(?:al)? code|offer (?:ends|expires|valid)|for a limited period|"
    r"through (?:january|february|march|april|may|june|july|august|september|october|november|december)|"
    r"until (?:january|february|march|april|may|june|july|august|september|october|november|december)|"
    r"black friday|cyber monday|holiday (?:sale|season|shipping deadline)|this season)",
    re.I,
)


def stale_reasons(text: str, last_updated: str | None, today: date, stale_days: int = 365) -> list[str]:
    """Code-only checks: an old last-updated date, mentions of past years, or promo language."""
    reasons = []
    if last_updated:
        try:
            age = (today - date.fromisoformat(last_updated)).days
            if age > stale_days:
                reasons.append(f"last updated {last_updated} ({age // 30} months ago)")
        except ValueError:
            pass
    past = sorted({y for y in YEAR_RE.findall(text) if 2000 <= int(y) < today.year})
    if past:
        reasons.append("mentions past year(s): " + ", ".join(past))
    promos = sorted({m.group(0).lower() for m in PROMO_RE.finditer(text)})
    if promos:
        reasons.append("promo or seasonal wording: " + ", ".join(promos[:4]))
    return reasons


def fact_mentions(fact: dict, reasons: list[str], today: date) -> bool:
    """Prefer facts whose own quote carries the stale signal; article-level age applies to every fact."""
    q = fact["exact_quote"]
    if any(r.startswith("last updated") for r in reasons):
        return True
    return bool([y for y in YEAR_RE.findall(q) if int(y) < today.year]) or bool(PROMO_RE.search(q))


def stale_state(item: dict, article: dict, reasons: list[str], today: date) -> dict[str, Any]:
    return {
        "today": today.isoformat(),
        "page_title": article["title"],
        "url": article["url"],
        "page_last_updated": article.get("last_updated") or "not shown",
        "fact": item.get("exact_quote") or item.get("excerpt"),
        "customer_question": item.get("customer_question"),
        "signals_found_by_code": reasons,
    }


def judge_stale(drex, state: dict, *, audit_id: str | None = None) -> float:
    data = drex.system_one(state, STALE_QUESTIONS, audit_id=audit_id, step="stale", purpose="judge_stale")
    return option_probabilities(data["answers"])["is_stale"]["yes"]
