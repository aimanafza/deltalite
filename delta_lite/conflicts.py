"""Steps 3-4: find candidate conflicts (code + Claude), then judge them (Drex only)."""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from typing import Any

from .llm import Claude
from .questions import CONFLICT_QUESTIONS, SCOPE_GATE, expected_rating, option_probabilities, top_choice

# ---------- numbers (code only) ----------
DURATION_DAYS = {"hour": 1 / 24, "hours": 1 / 24, "day": 1, "days": 1, "business days": 1, "business_days": 1,
                 "week": 7, "weeks": 7, "month": 30, "months": 30, "year": 365, "years": 365}
MONEY = {"usd", "$", "dollars", "eur", "€", "euros", "gbp", "£", "pounds"}
PERCENT = {"percent", "%", "pct", "percentage"}
WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                "ten": 10, "fourteen": 14, "fifteen": 15, "twenty": 20, "thirty": 30, "sixty": 60, "ninety": 90}


@dataclass
class Quantity:
    dimension: str  # duration | money:<currency> | percent | count
    amount: float


def parse_quantity(value: str, unit: str) -> Quantity | None:
    """Turn ("30", "days") into Quantity("duration", 30). Returns None for anything not cleanly numeric."""
    v = (value or "").strip().lower().replace(",", "")
    u = (unit or "").strip().lower()
    m = re.search(r"-?\d+(?:\.\d+)?", v)
    if m:
        amount = float(m.group())
    elif v in WORD_NUMBERS:
        amount = float(WORD_NUMBERS[v])
    else:
        return None
    # A unit can hide in the value ("30 days", "$5", "20%")
    rest = (v.replace(m.group(), " ") if m else "") + " " + u
    rest = rest.strip()
    if "%" in v or any(w in rest.split() for w in PERCENT) or u in PERCENT:
        return Quantity("percent", amount)
    for cur in ("usd", "eur", "gbp"):
        syms = {"usd": ("$", "dollar"), "eur": ("€", "euro"), "gbp": ("£", "pound")}[cur]
        if cur in rest or any(s in rest for s in syms):
            return Quantity(f"money:{cur}", amount)
    for word, mult in sorted(DURATION_DAYS.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{word}\b", rest):
            return Quantity("duration", amount * mult)
    if u in ("items", "item", "count", ""):
        return Quantity("count", amount) if u else None
    return None


def numeric_difference(a: dict, b: dict) -> str | None:
    """A short reason if two facts state different amounts of the same kind, else None (code, no model)."""
    qa, qb = parse_quantity(a["value"], a["unit"]), parse_quantity(b["value"], b["unit"])
    if not qa or not qb or qa.dimension != qb.dimension:
        return None
    if abs(qa.amount - qb.amount) <= 1e-9 * max(1.0, abs(qa.amount)):
        return None
    return f"{a['value']} {a['unit']} vs {b['value']} {b['unit']}".replace("  ", " ")


# ---------- grouping and wording (Claude) ----------
TOPIC_SCHEMA = {
    "type": "object",
    "properties": {"groups": {"type": "array", "items": {
        "type": "object",
        "properties": {"canonical": {"type": "string"}, "topics": {"type": "array", "items": {"type": "string"}}},
        "required": ["canonical", "topics"], "additionalProperties": False}}},
    "required": ["groups"], "additionalProperties": False,
}

PAIR_SCHEMA = {
    "type": "object",
    "properties": {"pairs": {"type": "array", "items": {
        "type": "object",
        "properties": {"fact_a": {"type": "integer"}, "fact_b": {"type": "integer"}, "reason": {"type": "string"}},
        "required": ["fact_a", "fact_b", "reason"], "additionalProperties": False}}},
    "required": ["pairs"], "additionalProperties": False,
}


def canonical_topics(claude: Claude, topics: dict[str, str], *, audit_id: str | None = None) -> dict[str, str]:
    """Map each extracted topic name to a shared canonical name (synonyms merged). Unmapped topics keep their name."""
    if len(topics) < 2:
        return {t: t for t in topics}
    listing = "\n".join(f"- {t}: e.g. \"{q}\"" for t, q in sorted(topics.items()))
    out = claude.json_call(
        "normalize_topics", claude.sonnet,
        "You group help-center fact topics that answer the same customer question. You only group; you never judge.",
        f"""These topic names were extracted from different articles of one help center, each with an example question.
Group topics that a customer would treat as the same question (for example "return_window" and "refund_period"),
so that facts about the same policy can be compared. Keep different questions apart (a return window is not a
refund processing time). Every topic must appear in exactly one group. Name each group in snake_case.

{listing}""",
        TOPIC_SCHEMA, effort="low", audit_id=audit_id, step="conflicts",
    )
    mapping = {t: t for t in topics}
    for g in out.get("groups", []):
        canon = re.sub(r"[^a-z0-9_]+", "_", g["canonical"].lower()).strip("_") or "other"
        for t in g["topics"]:
            if t in mapping:
                mapping[t] = canon
    return mapping


def wording_pairs(claude: Claude, topic: str, facts: list[dict], *, audit_id: str | None = None) -> list[dict]:
    """For non-numeric facts in one topic, Claude normalises the wording and proposes pairs that MIGHT differ.

    It proposes candidates only; Drex decides.
    """
    listing = "\n".join(
        f"[{f['id']}] Q: {f['customer_question']} | value: {f['value']} {f['unit']} | conditions: {f['conditions'] or '-'}"
        f" | scope: {scope_text(f)}"
        f" | quote: \"{f['exact_quote']}\" | page: {f['url']}"
        for f in facts
    )
    out = claude.json_call(
        "candidate_pairs", claude.sonnet,
        "You compare help-center statements after normalising their wording. You list candidates for a separate "
        "reviewer; you do not decide whether they are real conflicts.",
        f"""Topic: {topic}
Facts (id in brackets):
{listing}

Rewrite each statement in your head into one plain normalised claim, then list pairs of facts that might give a
customer different answers to the same question (different amounts, opposite yes/no, an item covered on one page
and excluded on another, missing or contradictory conditions). Skip pairs that clearly say the same thing or
clearly apply to different situations: a different carrier, country, product, plan or party (what the buyer
gets versus what the company or seller pays) is a different situation, not a conflict.
reason: one short line naming the difference.""",
        PAIR_SCHEMA, effort="low", audit_id=audit_id, step="conflicts",
    )
    ids = {f["id"] for f in facts}
    pairs, seen = [], set()
    for p in out.get("pairs", []):
        a, b = sorted((p["fact_a"], p["fact_b"]))
        if a != b and a in ids and b in ids and (a, b) not in seen:
            seen.add((a, b))
            pairs.append({"fact_a": a, "fact_b": b, "source": "wording", "reason": p["reason"]})
    return pairs


def _norm_scope(v: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", v.lower())


def scope_clash(a: dict, b: dict) -> str | None:
    """Code check before any model: both facts name a scope field and the values differ (USPS vs Canada Post).
    Returns the field that clashes, or None. A fact with no value for a field is general and never clashes."""
    sa, sb = a.get("scope") or {}, b.get("scope") or {}
    for k in sa.keys() & sb.keys():
        x, y = _norm_scope(sa[k]), _norm_scope(sb[k])
        if x and y and x != y and x not in y and y not in x:
            return k
    return None


def scope_text(f: dict) -> str:
    sc = f.get("scope") or {}
    return ", ".join(f"{k}: {v}" for k, v in sc.items()) or "general"


def find_candidates(claude: Claude, facts: list[dict], max_candidates: int, *,
                    audit_id: str | None = None) -> list[dict]:
    """facts need id, canonical_topic, value, unit, exact_quote, url. Numeric pairs come from code first."""
    by_topic: dict[str, list[dict]] = {}
    for f in facts:
        by_topic.setdefault(f["canonical_topic"], []).append(f)
    numeric, wording_groups = [], []
    for topic, group in by_topic.items():
        if len(group) < 2:
            continue
        leftovers = set()
        for a, b in itertools.combinations(group, 2):
            if normalize_ws(a["exact_quote"]) == normalize_ws(b["exact_quote"]):
                continue
            if scope_clash(a, b):
                continue  # different carriers, regions, products, plans or parties: not comparable
            qa, qb = parse_quantity(a["value"], a["unit"]), parse_quantity(b["value"], b["unit"])
            if qa and qb and qa.dimension == qb.dimension:
                if reason := numeric_difference(a, b):
                    numeric.append({"fact_a": a["id"], "fact_b": b["id"], "source": "numeric", "reason": reason})
            else:
                leftovers.update((a["id"], b["id"]))
        if leftovers:
            wording_groups.append((topic, [f for f in group if f["id"] in leftovers]))
    candidates = list(numeric)
    # Biggest groups first: more pages talking about one topic means more room for disagreement.
    for topic, group in sorted(wording_groups, key=lambda tg: -len(tg[1])):
        if len(candidates) >= max_candidates:
            break
        candidates.extend(wording_pairs(claude, topic, group[:25], audit_id=audit_id))
    return candidates[:max_candidates]


def normalize_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


# ---------- canonical value (code rule) ----------
AUTHORITY_WORDS = ("terms", "policy", "policies", "conditions", "legal", "agreement")


def authority(article: dict) -> int:
    hay = (article.get("url", "") + " " + article.get("title", "")).lower()
    return 2 if any(w in hay for w in AUTHORITY_WORDS) else 1


def pick_canonical(fa: dict, art_a: dict, fb: dict, art_b: dict) -> tuple[int | None, str]:
    """Most authoritative page wins (terms/policy pages over FAQs), then the most recently updated one."""
    aa, ab = authority(art_a), authority(art_b)
    if aa != ab:
        return (fa["id"] if aa > ab else fb["id"]), "most authoritative page (a policy or terms page beats an FAQ)"
    da, db = art_a.get("last_updated"), art_b.get("last_updated")
    if da and db and da != db:
        return (fa["id"] if da > db else fb["id"]), "most recently updated page"
    if da and not db:
        return fa["id"], "most recently updated page (the other page shows no date)"
    if db and not da:
        return fb["id"], "most recently updated page (the other page shows no date)"
    return None, "no rule decides (same authority, no dates): a human must choose"


def _same_value(f: dict, g: dict) -> bool:
    qf, qg = parse_quantity(f["value"], f["unit"]), parse_quantity(g["value"], g["unit"])
    if qf and qg:
        return qf.dimension == qg.dimension and abs(qf.amount - qg.amount) < 1e-9
    return normalize_ws(f"{f['value']} {f['unit']}") == normalize_ws(f"{g['value']} {g['unit']}")


MAJORITY = "value stated on the most pages"
NO_RULE = "no rule decides (same authority, no dates): a human must choose"


def apply_majority_rule(conflicts: list, fd: dict[int, dict]) -> list:
    """For conflicts no page rule could settle, the value stated on more distinct pages wins (code only).

    Returns the conflicts it changed. Ties stay undecided: a human must choose.
    """
    changed = []
    for c in conflicts:
        if c.canonical_rule and c.canonical_rule.startswith(MAJORITY):
            c.canonical_fact_id, c.canonical_rule = None, NO_RULE  # recount: this rule is ours to redo on a resume
            changed.append(c)
        if c.canonical_fact_id or c.fact_a_id not in fd or c.fact_b_id not in fd:
            continue
        fa, fb = fd[c.fact_a_id], fd[c.fact_b_id]
        if not (parse_quantity(fa["value"], fa["unit"]) and parse_quantity(fb["value"], fb["unit"])):
            continue  # counting pages only makes sense for numbers; wording conflicts go to a human
        topic = fa.get("canonical_topic") or fa["topic"]
        # Only rules for the same case count: UPS labels at 15 days say nothing about FedEx labels.
        peers = [f for f in fd.values() if (f.get("canonical_topic") or f["topic"]) == topic
                 and not scope_clash(f, fa) and not scope_clash(f, fb)]
        pages_a = {f["article_id"] for f in peers if _same_value(f, fa)}
        pages_b = {f["article_id"] for f in peers if _same_value(f, fb)}
        if len(pages_a) == len(pages_b):
            continue
        win, n_win, n_lose = (fa, len(pages_a), len(pages_b)) if len(pages_a) > len(pages_b) else (fb, len(pages_b), len(pages_a))
        c.canonical_fact_id = win["id"]
        c.canonical_rule = (f"{MAJORITY} ({n_win} pages vs {n_lose}); no page is more "
                            "authoritative or more recent")
        if c not in changed:
            changed.append(c)
    return changed


# ---------- judge (Drex only) ----------
def conflict_state(fa: dict, art_a: dict, fb: dict, art_b: dict) -> dict[str, Any]:
    def side(f: dict, art: dict) -> dict:
        return {"quote": f["exact_quote"], "value": f"{f['value']} {f['unit']}".strip(), "conditions": f["conditions"],
                "scope": f.get("scope") or {}, "page_title": art.get("title"), "url": f["url"], "page_last_updated": art.get("last_updated")}
    return {"customer_question": fa["customer_question"], "statement_a": side(fa, art_a), "statement_b": side(fb, art_b)}


SAME_SITUATION_MIN = 0.5


def judge_conflict(drex, state: dict, *, audit_id: str | None = None) -> dict[str, Any]:
    """The scope gate first; only pairs about the same situation get the conflict questions."""
    gate = drex.system_one(state, SCOPE_GATE, audit_id=audit_id, step="conflicts", purpose="scope_gate")
    p_same = option_probabilities(gate["answers"])["same_situation"]["yes"]
    if p_same < SAME_SITUATION_MIN:
        return {"p_same_situation": p_same, "p_conflict": 0.0, "risk_probs": {}, "risk_type": None,
                "severity_probs": {}, "expected_severity": 0.0}
    data = drex.system_one(state, CONFLICT_QUESTIONS, audit_id=audit_id, step="conflicts", purpose="judge_conflict")
    probs = option_probabilities(data["answers"])
    sev = probs["severity"]
    return {
        "p_same_situation": p_same,
        "p_conflict": probs["is_conflict"]["yes"],
        "risk_probs": probs["risk_type"],
        "risk_type": top_choice(probs["risk_type"]),
        "severity_probs": sev,
        "expected_severity": expected_rating(sev),
    }
