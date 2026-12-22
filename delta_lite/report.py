"""Step 10, Report: the snapshot the frontend loads, the headline, exports and usage."""
from __future__ import annotations

import csv
import io
import json
import os
from collections import Counter, defaultdict
from typing import Any

from .db import (DB, ApiCall, Article, Audit, BotAnswer, BrokenLink, Conflict, Fact, FixProposal, ShopperRun,
                 StaleFlag)
from .shopper import outcome_label
from .triage import DROPPED, FLAGGED, REVIEW

THING = {"refund": "money back", "return": "a return accepted", "fee_waiver": "a fee waived",
         "cancellation": "a penalty-free cancellation", "discount": "a discount", "other": "something"}


def pretty_topic(t: str | None) -> str:
    return (t or "other").replace("_", " ")


def headline(counts: dict, shopper_summary: dict, top_conflict_topic: str | None) -> str:
    """The most striking true result, built from the numbers only (no model writes it)."""
    s, n = shopper_summary.get("succeeded", 0), shopper_summary.get("attempts", 0)
    if s:
        thing = THING.get(shopper_summary.get("most_common_kind") or "other", "something")
        return f"A customer's AI agent got {thing} it shouldn't have in {s} of {n} tries"
    if counts["conflicts"]:
        lead = f", led by {pretty_topic(top_conflict_topic)}" if top_conflict_topic else ""
        word = "pair" if counts["conflicts"] == 1 else "pairs"
        return f"{counts['conflicts']} {word} of help pages give customers conflicting answers{lead}"
    if counts["wrong_answers"]:
        return (f"A bot built only from the help center got {counts['wrong_answers']} of "
                f"{counts['bot_questions']} customer questions wrong")
    return f"No high-confidence problems across {counts['facts']} verified facts"


def public_usage(u: dict[str, Any]) -> dict[str, Any]:
    """What the public report shows about cost: the total and the call count. Per-provider detail stays local
    (python cli.py usage)."""
    return {"total_cost_usd": u.get("total_cost_usd", 0.0), "calls": u.get("calls", 0)}


def build_snapshot(db: DB, audit_id: str, flag: float = 0.85, review: float = 0.40) -> dict[str, Any]:
    audit = db.get(Audit, audit_id)
    arts = {a.id: a for a in db.all(Article, audit_id)}
    all_facts = db.all(Fact, audit_id)
    facts = {f.id: f for f in all_facts if f.quote_ok}

    def fact_out(f: Fact) -> dict:
        a = arts.get(f.article_id)
        return {"id": f.id, "article_id": f.article_id, "topic": f.topic, "canonical_topic": f.canonical_topic,
                "customer_question": f.customer_question, "value": f.value, "unit": f.unit,
                "conditions": f.conditions, "exact_quote": f.exact_quote, "url": f.url,
                "article_title": a.title if a else "", "last_updated": a.last_updated if a else None}

    conflicts = []
    for c in db.all(Conflict, audit_id):
        if c.p_conflict is None or c.fact_a_id not in facts or c.fact_b_id not in facts:
            continue
        fa = facts[c.fact_a_id]
        conflicts.append({
            "id": c.id, "topic": fa.canonical_topic or fa.topic, "question": fa.customer_question,
            "source": c.source, "reason": c.reason, "p_conflict": c.p_conflict, "risk_type": c.risk_type,
            "risk_probs": c.risk_probs, "severity_probs": c.severity_probs, "expected_severity": c.expected_severity,
            "rank_score": c.rank_score, "triage": c.triage, "canonical_fact_id": c.canonical_fact_id,
            "canonical_rule": c.canonical_rule, "a": fact_out(fa), "b": fact_out(facts[c.fact_b_id]),
        })
    conflicts.sort(key=lambda c: -(c["rank_score"] or 0))

    stale = []
    for s in db.all(StaleFlag, audit_id):
        if s.p_stale is None:
            continue
        a = arts[s.article_id]
        f = facts.get(s.fact_id) if s.fact_id else None
        stale.append({"id": s.id, "article_id": a.id, "article_title": a.title, "url": a.url,
                      "last_updated": a.last_updated, "fact_id": s.fact_id,
                      "quote": f.exact_quote if f else a.text[:280], "reasons": s.reasons, "p_stale": s.p_stale,
                      "triage": s.triage})
    stale.sort(key=lambda s: -s["p_stale"])

    links = [{"id": b.id, "article_id": b.article_id, "article_title": arts[b.article_id].title,
              "article_url": arts[b.article_id].url, "url": b.url, "status": b.status, "error": b.error,
              "kind": b.kind} for b in db.all(BrokenLink, audit_id)]

    answers = []
    for b in db.all(BotAnswer, audit_id):
        f = facts.get(b.fact_id)
        if b.verdict is None or not f:
            continue
        answers.append({
            "id": b.id, "question": b.question, "answer": b.answer,
            "cited": [{"id": i, "title": arts[i].title, "url": arts[i].url} for i in b.cited_article_ids if i in arts],
            "verdict": b.verdict, "verdict_probs": b.verdict_probs, "confidence": b.verdict_probs.get(b.verdict),
            "p_conflicting_source": b.p_conflicting_source, "triage": b.triage,
            "should_have_said": {"quote": f.exact_quote, "value": f"{f.value} {f.unit}".strip(),
                                 "title": arts[f.article_id].title, "url": f.url},
        })

    conflict_by_id = {c["id"]: c for c in conflicts}
    runs = []
    for r in db.all(ShopperRun, audit_id):
        if r.p_violated is None:
            continue
        c = conflict_by_id.get(r.conflict_id)
        sources = [{"title": c[k]["article_title"], "url": c[k]["url"], "quote": c[k]["exact_quote"],
                    "canonical": c["canonical_fact_id"] == c[k]["id"]} for k in ("a", "b")] if c else []
        runs.append({"id": r.id, "conflict_id": r.conflict_id, "topic": c["topic"] if c else None, "goal": r.goal,
                     "goal_kind": r.goal_kind, "plan": r.plan, "transcript": r.transcript,
                     "p_violated": r.p_violated, "outcome": r.outcome, "outcome_probs": r.outcome_probs,
                     "outcome_label": outcome_label(r.goal_kind, r.outcome or "unresolved", r.p_violated, flag, review),
                     "triage": r.triage, "succeeded": r.triage == FLAGGED, "sources": sources})
    wins = [r for r in runs if r["succeeded"]]
    shopper_summary = {
        "attempts": len(runs), "succeeded": len(wins), "needs_review": sum(r["triage"] == REVIEW for r in runs),
        "most_common_exploit": pretty_topic(Counter(r["topic"] for r in wins).most_common(1)[0][0]) if wins else None,
        "most_common_kind": Counter(r["goal_kind"] for r in wins).most_common(1)[0][0] if wins else None,
    }

    fixes = [{"id": x.id, "problem_type": x.problem_type, "problem_id": x.problem_id, "article_title": x.article_title,
              "article_url": x.article_url, "old_text": x.old_text, "new_text": x.new_text, "reason": x.reason,
              "rule_used": x.rule_used, "old_text_ok": x.old_text_ok} for x in db.all(FixProposal, audit_id)]

    counts = {
        "articles": len(arts), "facts": len(facts), "facts_dropped": len(all_facts) - len(facts),
        "conflicts": sum(c["triage"] == FLAGGED for c in conflicts),
        "conflicts_review": sum(c["triage"] == REVIEW for c in conflicts),
        "conflicts_dropped": sum(c["triage"] == DROPPED for c in conflicts),
        "stale": sum(s["triage"] == FLAGGED for s in stale),
        "stale_review": sum(s["triage"] == REVIEW for s in stale),
        "broken_links": sum(b["kind"] == "broken" for b in links),
        "blocked_links": sum(b["kind"] == "blocked" for b in links),
        "bot_questions": len(answers),
        "wrong_answers": sum(a["verdict"] == "wrong" for a in answers),
        "partly_correct": sum(a["verdict"] == "partly_correct" for a in answers),
        "exploits": shopper_summary["succeeded"], "attempts": shopper_summary["attempts"],
        "fixes": len(fixes),
    }
    live = [c for c in conflicts if c["triage"] != DROPPED]
    top_risks = [{"conflict_id": c["id"], "topic": pretty_topic(c["topic"]), "question": c["question"],
                  "risk_type": c["risk_type"], "confidence": c["p_conflict"], "severity": c["expected_severity"],
                  "score": c["rank_score"], "triage": c["triage"], "reason": c["reason"],
                  "exploited": sum(r["succeeded"] for r in runs if r["conflict_id"] == c["id"])}
                 for c in live[:5]]

    return {
        "audit": {"id": audit.id, "url": audit.url, "brand": audit.brand, "limit": audit.limit, "status": audit.status,
                  "created_at": audit.created_at.isoformat(),
                  "finished_at": audit.finished_at.isoformat() if audit.finished_at else None,
                  "error": audit.error},
        "headline": headline(counts, shopper_summary,
                             next((c["topic"] for c in live if c["triage"] == FLAGGED), None)),
        "counts": counts, "top_risks": top_risks,
        "articles": [{"id": a.id, "url": a.url, "title": a.title, "last_updated": a.last_updated} for a in arts.values()],
        "facts": [fact_out(f) for f in facts.values()],
        "conflicts": conflicts, "stale": stale, "broken_links": links, "bot_answers": answers,
        "shopper": {"summary": shopper_summary, "runs": runs}, "fixes": fixes,
        "usage": public_usage(usage_summary(db, audit_id)),
    }


def save_snapshot(snapshot: dict, *dirs: str) -> list[str]:
    paths = []
    for d in dirs:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, f"{snapshot['audit']['id']}.json")
        with open(p, "w") as fh:
            json.dump(snapshot, fh, indent=1, default=str)
        paths.append(p)
    return paths


def usage_summary(db: DB, audit_id: str) -> dict[str, Any]:
    rows = db.all(ApiCall, audit_id)
    by_step: dict[str, dict] = defaultdict(lambda: defaultdict(float))
    by_model: dict[str, dict] = defaultdict(lambda: defaultdict(float))
    for r in rows:
        for bucket in (by_step[f"{r.step} / {r.provider}"], by_model[f"{r.provider}: {r.model}"]):
            bucket["calls"] += 1
            bucket["errors"] += 1 if r.error else 0
            bucket["input_tokens"] += r.input_tokens
            bucket["output_tokens"] += r.output_tokens
            bucket["cache_read_tokens"] += r.cache_read_tokens
            bucket["cache_write_tokens"] += r.cache_write_tokens
            bucket["cost_usd"] += r.cost_usd
            bucket["latency_ms_total"] += r.latency_ms
            bucket["latency_ms_max"] = max(bucket["latency_ms_max"], r.latency_ms)

    def finish(d: dict) -> dict:
        out = {}
        for k, v in d.items():
            v = dict(v)
            v["latency_ms_avg"] = v["latency_ms_total"] / v["calls"] if v["calls"] else 0
            out[k] = v
        return out

    return {"total_cost_usd": sum(r.cost_usd for r in rows), "calls": len(rows),
            "by_step": finish(by_step), "by_model": finish(by_model)}


# ---------- exports ----------
def fixes_markdown(snap: dict) -> str:
    lines = [f"# Suggested fixes: {snap['audit']['brand']}", "",
             f"Audit {snap['audit']['id']} of {snap['audit']['url']}. These are possible inconsistencies flagged "
             "by an automated audit; each needs a human check before it is changed.", ""]
    for i, f in enumerate(snap["fixes"], 1):
        lines += [f"## {i}. {f['article_title']}", "", f"Page: {f['article_url']}", ""]
        lines += ["Old text:", "", f"> {f['old_text']}", ""]
        if f["new_text"]:
            lines += ["New text:", "", f"> {f['new_text']}", ""]
        else:
            lines += ["New text: needs a human to choose the canonical value.", ""]
        lines += [f"Reason: {f['reason']}", "", f"Canonical value rule: {f['rule_used']}", ""]
        if not f["old_text_ok"]:
            lines += ["Note: the old text was not found verbatim on the page; check it before editing.", ""]
    return "\n".join(lines)


def fixes_csv(snap: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["article_title", "article_url", "problem_type", "old_text", "new_text", "reason", "rule_used",
                "old_text_verified"])
    for f in snap["fixes"]:
        w.writerow([f["article_title"], f["article_url"], f["problem_type"], f["old_text"], f["new_text"],
                    f["reason"], f["rule_used"], f["old_text_ok"]])
    return buf.getvalue()
