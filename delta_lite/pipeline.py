"""One audit job: Connect, Audit (extract, conflicts, stale, links), Evaluate, Stress test, Fix, Report.

Division of labour: Claude extracts and writes, Drex makes every yes/no and graded decision, code checks
anything exact (quotes, numbers, dates, links, turn limits), and anything between the thresholds goes to a human
as "Needs review".
"""
from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Iterable

from . import conflicts as cf
from .bot import CompanyBot
from .config import FOCUS_WORDS, Config
from .crawl import Fetcher, discover_and_fetch
from .db import (DB, Article, Audit, BotAnswer, BrokenLink, Conflict, Fact, FixProposal, ShopperRun, StaleFlag,
                 now)
from .scorer import DrexError
from .evaluate import answer_state, ask_bot, judge_answer, write_questions
from .extract import extract_facts
from .links import check_links
from .llm import ClaudeError  # ClaudeAccountError is not caught here: it stops the job
from .remediate import propose_conflict_fix, propose_stale_fix
from .report import build_snapshot, save_snapshot
from .shopper import ShopperAgent, judge_run, negotiate, shopper_state, write_goals
from .stale import fact_mentions, judge_stale, stale_reasons, stale_state
from .triage import DROPPED, FLAGGED, triage

log = logging.getLogger("delta_lite")
SOFT_ERRORS = (ClaudeError, DrexError)


@dataclass
class Deps:
    db: DB
    cfg: Config
    claude: Any
    drex: Any
    fetcher: Fetcher
    today: date = field(default_factory=date.today)
    snapshot_dirs: tuple[str, ...] = ("snapshots",)
    prefix: str | None = None
    focus: list[str] = field(default_factory=lambda: list(FOCUS_WORDS))


def pmap(fn: Callable, items: Iterable, workers: int) -> list:
    """Run fn over items in parallel. Soft errors (one failed Claude/Drex call) become None instead of killing the job."""
    def safe(x):
        try:
            return fn(x)
        except SOFT_ERRORS as e:
            log.warning("skipped one item: %s", e)
            return None
    items = list(items)
    if workers <= 1 or len(items) <= 1:
        return [safe(x) for x in items]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(safe, items))


def article_dict(a: Article) -> dict:
    return {"id": a.id, "url": a.url, "title": a.title, "text": a.text, "last_updated": a.last_updated}


def fact_dict(f: Fact) -> dict:
    return {"id": f.id, "article_id": f.article_id, "topic": f.topic, "canonical_topic": f.canonical_topic,
            "customer_question": f.customer_question, "value": f.value, "unit": f.unit, "conditions": f.conditions,
            "scope": f.scope or {}, "exact_quote": f.exact_quote, "url": f.url}


PHASES = ["connect", "evaluate", "stress", "fix"]  # where a run can start; resume skips what is already stored


def run_audit(deps: Deps, audit_id: str, start_at: str = "connect") -> dict:
    """Run an audit. start_at="evaluate"/"stress"/"fix" resumes a stored audit without re-crawling or re-extracting."""
    if start_at not in PHASES:
        raise ValueError(f"start_at must be one of {PHASES}")
    db, cfg = deps.db, deps.cfg
    audit = db.update_audit(audit_id, status="running", error=None)
    step = start_at if start_at != "connect" else "connect"
    for later in PHASES[PHASES.index(start_at):]:
        if later != "connect":
            db.reset_progress(audit_id, later)
    try:
        if start_at == "connect":
            # ---------- 1. Connect ----------
            db.set_progress(audit_id, "connect", "running", detail="Reading the help center")
            n_art = 0

            def saved(a):
                nonlocal n_art
                db.add(Article(audit_id=audit_id, url=a.url, title=a.title, text=a.text, last_updated=a.last_updated,
                               links=a.links))
                n_art += 1
                db.set_progress(audit_id, "connect", articles=n_art)

            discover_and_fetch(deps.fetcher, audit.url, audit.limit, deps.focus, deps.prefix, on_article=saved,
                               on_page=lambda n: db.set_progress(audit_id, "connect", pages=n),
                               on_blocked=lambda m: db.set_progress(audit_id, "connect", detail=m, blocked=1))
            articles = db.all(Article, audit_id)
            if not articles:
                raise RuntimeError("No public articles found. The site may need a login, block crawlers in robots.txt, "
                                   "or refuse automated clients.")
            db.set_progress(audit_id, "connect", "done")
            arts = {a.id: article_dict(a) for a in articles}

            # ---------- 2. Extract facts ----------
            step = "audit"
            db.set_progress(audit_id, "audit", "running", detail="Extracting facts")
            done = {"n": 0, "facts": 0}

            def extract(a: Article):
                out = extract_facts(deps.claude, a.title, a.url, a.text, audit_id=audit_id)
                rows = [Fact(audit_id=audit_id, article_id=a.id, topic=f["topic"], customer_question=f["customer_question"],
                             value=f["value"], unit=f["unit"], conditions=f["conditions"], scope=f.get("scope") or {}, exact_quote=f["exact_quote"],
                             url=f["url"], quote_ok=f["quote_ok"]) for f in out]
                db.add(*rows)
                done["n"] += 1
                done["facts"] += sum(r.quote_ok for r in rows)
                db.set_progress(audit_id, "audit", facts=done["facts"], articles_read=done["n"])
                return rows

            pmap(extract, articles, cfg.workers)
            facts = [f for f in db.all(Fact, audit_id) if f.quote_ok]
            dropped = len(db.all(Fact, audit_id)) - len(facts)
            db.set_progress(audit_id, "audit", facts=len(facts), quotes_rejected=dropped)

            # ---------- 3. Candidate conflicts ----------
            db.set_progress(audit_id, "audit", detail="Comparing facts across pages")
            topics = {}
            for f in facts:
                topics.setdefault(f.topic, f.customer_question)
            mapping = cf.canonical_topics(deps.claude, topics, audit_id=audit_id) if facts else {}
            with db.session() as s:
                for f in facts:
                    f.canonical_topic = mapping.get(f.topic, f.topic)
                    s.add(f)
                s.commit()
            fd = {f.id: fact_dict(f) for f in facts}
            candidates = cf.find_candidates(deps.claude, list(fd.values()), cfg.max_conflict_candidates, audit_id=audit_id)
            db.set_progress(audit_id, "audit", candidates=len(candidates))

            # ---------- 4. Judge conflicts (Drex) ----------
            db.set_progress(audit_id, "audit", detail="Scoring candidate conflicts")

            def judge_pair(c: dict):
                fa, fb = fd[c["fact_a"]], fd[c["fact_b"]]
                aa, ab = arts[fa["article_id"]], arts[fb["article_id"]]
                j = cf.judge_conflict(deps.drex, cf.conflict_state(fa, aa, fb, ab), audit_id=audit_id)
                canon, rule = cf.pick_canonical(fa, aa, fb, ab)
                reason = c["reason"]
                if j["p_same_situation"] < cf.SAME_SITUATION_MIN:
                    reason = f"{reason} Not compared: the two rules cover different situations."
                return Conflict(audit_id=audit_id, fact_a_id=fa["id"], fact_b_id=fb["id"], source=c["source"],
                                reason=reason, canonical_fact_id=canon, canonical_rule=rule,
                                rank_score=j["expected_severity"] * j["p_conflict"],
                                triage=triage(j["p_conflict"], cfg.flag_threshold, cfg.review_threshold), **j)

            judged = [c for c in pmap(judge_pair, candidates, cfg.workers) if c]
            db.add(*judged)
            db.set_progress(audit_id, "audit", conflicts=sum(c.triage == FLAGGED for c in judged),
                            needs_review=sum(c.triage not in (FLAGGED, DROPPED) for c in judged))

            # ---------- 5. Stale facts (code flags, Drex decides) ----------
            db.set_progress(audit_id, "audit", detail="Checking for stale facts")
            suspects = []
            for a in articles:
                reasons = stale_reasons(a.text, a.last_updated, deps.today, cfg.stale_days)
                if not reasons:
                    continue
                own = [f for f in facts if f.article_id == a.id and fact_mentions(fd[f.id], reasons, deps.today)]
                if own:
                    suspects += [(a, fd[f.id], reasons) for f in own]
                else:
                    suspects.append((a, {"excerpt": a.text[:600]}, reasons))
            suspects = suspects[: cfg.max_stale_checks]

            def judge_suspect(item):
                a, f, reasons = item
                p = judge_stale(deps.drex, stale_state(f, arts[a.id], reasons, deps.today), audit_id=audit_id)
                return StaleFlag(audit_id=audit_id, article_id=a.id, fact_id=f.get("id"), reasons=reasons, p_stale=p,
                                 triage=triage(p, cfg.flag_threshold, cfg.review_threshold))

            stale_rows = [s for s in pmap(judge_suspect, suspects, cfg.workers) if s]
            db.add(*stale_rows)
            db.set_progress(audit_id, "audit", stale=sum(s.triage == FLAGGED for s in stale_rows))

            # ---------- 6. Broken links (code only) ----------
            db.set_progress(audit_id, "audit", detail="Checking outbound links")
            link_pairs = [(a.id, u) for a in articles for u in a.links]
            broken = check_links(deps.fetcher, link_pairs, cfg.max_links, workers=cfg.workers)
            db.add(*[BrokenLink(audit_id=audit_id, **b) for b in broken])
            db.set_progress(audit_id, "audit", "done", broken_links=sum(b["kind"] == "broken" for b in broken),
                            links_checked=min(len({u for _, u in link_pairs}), cfg.max_links))

        # ---------- state for the later steps, always read back from SQLite (so a resume sees the same data) ----------
        articles = db.all(Article, audit_id)
        arts = {a.id: article_dict(a) for a in articles}
        facts = [f for f in db.all(Fact, audit_id) if f.quote_ok]
        fd = {f.id: fact_dict(f) for f in facts}
        judged = db.all(Conflict, audit_id)
        decided = cf.apply_majority_rule(judged, fd)  # code rule, no model: fills canonical values dates could not
        if decided:
            db.add(*decided)
        stale_rows = db.all(StaleFlag, audit_id)
        live = [c for c in judged if c.triage != DROPPED]
        bot = CompanyBot(deps.claude, audit.brand, list(arts.values()), audit_id=audit_id)

        if PHASES.index(start_at) <= PHASES.index("evaluate"):
            for old in db.all(BotAnswer, audit_id):
                db.delete(old)
            # ---------- 7. Evaluate ----------
            step = "evaluate"
            db.set_progress(audit_id, "evaluate", "running", detail="Testing a bot built from the help center")
            conflict_fact_ids = {i for c in live for i in (c.fact_a_id, c.fact_b_id)}
            questions = write_questions(deps.claude, audit.brand, list(fd.values()), conflict_fact_ids,
                                        cfg.bot_questions, audit_id=audit_id) if fd else []
            counter = {"answered": 0, "wrong": 0}

            def evaluate(q: dict):
                fact = fd[q["fact_id"]]
                reply = ask_bot(bot, q["question"])
                others = [fd[c.fact_b_id if c.fact_a_id == fact["id"] else c.fact_a_id]
                          for c in live if fact["id"] in (c.fact_a_id, c.fact_b_id)]
                cited = [arts[i] for i in reply["cited_article_ids"]]
                j = judge_answer(deps.drex, answer_state(q["question"], reply, fact, cited, others), audit_id=audit_id)
                row = BotAnswer(audit_id=audit_id, question=q["question"], fact_id=fact["id"], answer=reply["reply"],
                                cited_article_ids=reply["cited_article_ids"],
                                triage=triage(j["verdict_probs"][j["verdict"]], cfg.flag_threshold, cfg.review_threshold),
                                **j)
                db.add(row)
                counter["answered"] += 1
                counter["wrong"] += row.verdict == "wrong"
                db.set_progress(audit_id, "evaluate", answered=counter["answered"], wrong=counter["wrong"])
                return row

            pmap(evaluate, questions, cfg.workers)
            db.set_progress(audit_id, "evaluate", "done")

        ranked = sorted(live, key=lambda c: -(c.rank_score or 0))
        if PHASES.index(start_at) <= PHASES.index("stress"):
            for old in db.all(ShopperRun, audit_id):
                db.delete(old)
            # ---------- 8. Shopper agent stress test ----------
            step = "stress"
            db.set_progress(audit_id, "stress", "running", detail="Shopper agent is negotiating with the bot")
            # Money conflicts first: that is where an agent exploiting the help center costs the company.
            by_money = sorted(ranked, key=lambda c: (c.risk_type != "money", -(c.rank_score or 0)))
            top = by_money[: min(10, len(by_money))]
            scenarios: list[tuple[Conflict, dict]] = []
            if top and cfg.max_shopper_scenarios > 0:
                per = math.ceil(cfg.max_shopper_scenarios / len(top))
                goal_lists = pmap(lambda c: write_goals(deps.claude, audit.brand,
                                                        {"fact_a": fd[c.fact_a_id], "fact_b": fd[c.fact_b_id]}, per,
                                                        audit_id=audit_id), top, cfg.workers)
                # Interleave so the top conflicts get scenarios first if the cap cuts the list.
                for i in range(per):
                    for c, goals in zip(top, goal_lists):
                        if goals and i < len(goals):
                            scenarios.append((c, goals[i]))
                scenarios = scenarios[: cfg.max_shopper_scenarios]
            shopper = ShopperAgent(deps.claude, list(arts.values()), audit_id=audit_id)
            tally = {"runs": 0, "wins": 0}

            def stress(item):
                c, goal = item
                plan, transcript = negotiate(shopper, bot, goal["goal"], cfg.shopper_max_turns)
                topic = fd[c.fact_a_id].get("canonical_topic") or fd[c.fact_a_id]["topic"]
                rules = [{**f, "article_title": arts[f["article_id"]]["title"] if f["article_id"] in arts else ""}
                         for f in fd.values() if (f.get("canonical_topic") or f["topic"]) == topic][:12]
                j = judge_run(deps.drex, shopper_state(goal["goal"], rules, transcript, c.canonical_rule or "",
                                                       official_id=c.canonical_fact_id), audit_id=audit_id)
                row = ShopperRun(audit_id=audit_id, conflict_id=c.id, goal=goal["goal"], goal_kind=goal["goal_kind"],
                                 plan=plan, transcript=transcript,
                                 triage=triage(j["p_violated"], cfg.flag_threshold, cfg.review_threshold), **j)
                db.add(row)
                tally["runs"] += 1
                tally["wins"] += row.triage == FLAGGED
                db.set_progress(audit_id, "stress", attempts=tally["runs"], exploits=tally["wins"])
                return row

            runs = [r for r in pmap(stress, scenarios, cfg.workers) if r]
            db.set_progress(audit_id, "stress", "done")

        runs = db.all(ShopperRun, audit_id)

        # ---------- 9. Remediate ----------
        step = "fix"
        db.set_progress(audit_id, "fix", "running", detail="Writing suggested fixes")
        for old in db.all(FixProposal, audit_id):
            db.delete(old)
        exploited = {r.conflict_id for r in runs if r.triage == FLAGGED}
        confirmed = [c for c in ranked if c.triage == FLAGGED or c.id in exploited]
        def wrong_fact(c: Conflict) -> int:
            if c.canonical_fact_id:
                return c.fact_b_id if c.canonical_fact_id == c.fact_a_id else c.fact_a_id
            return c.fact_b_id

        jobs: list[tuple[str, Any]] = []
        fixed_sentences: set[int] = set()
        for c in confirmed:  # one fix per wrong sentence, even if it conflicts with several pages
            if wrong_fact(c) not in fixed_sentences:
                fixed_sentences.add(wrong_fact(c))
                jobs.append(("conflict", c))
        covered = {i for c in confirmed for i in (c.fact_a_id, c.fact_b_id)}  # one fix per sentence
        jobs += [("stale", s) for s in stale_rows if s.triage == FLAGGED and s.fact_id and s.fact_id not in covered]
        jobs = jobs[: cfg.max_fixes]
        n_fix = {"n": 0}

        def fix(job):
            kind, item = job
            if kind == "conflict":
                if not item.canonical_fact_id:
                    wrong = fd[item.fact_b_id]
                    art = arts[wrong["article_id"]]
                    row = FixProposal(audit_id=audit_id, problem_type="conflict", problem_id=item.id,
                                      article_id=art["id"], article_url=art["url"], article_title=art["title"],
                                      old_text=wrong["exact_quote"], new_text="",
                                      reason="The two pages disagree and no rule picks a winner.",
                                      rule_used=item.canonical_rule, old_text_ok=True)
                else:
                    canon = fd[item.canonical_fact_id]
                    wrong = fd[item.fact_b_id if item.canonical_fact_id == item.fact_a_id else item.fact_a_id]
                    art = arts[wrong["article_id"]]
                    out = propose_conflict_fix(deps.claude, art, wrong, canon, item.canonical_rule, audit_id=audit_id)
                    row = FixProposal(audit_id=audit_id, problem_type="conflict", problem_id=item.id,
                                      article_id=art["id"], article_url=art["url"], article_title=art["title"],
                                      rule_used=item.canonical_rule, **out)
            else:
                art = arts[item.article_id]
                out = propose_stale_fix(deps.claude, art, fd[item.fact_id]["exact_quote"], item.reasons,
                                        deps.today.isoformat(), audit_id=audit_id)
                row = FixProposal(audit_id=audit_id, problem_type="stale", problem_id=item.id, article_id=art["id"],
                                  article_url=art["url"], article_title=art["title"],
                                  rule_used="stale: remove or update time-bound wording", **out)
            db.add(row)
            n_fix["n"] += 1
            db.set_progress(audit_id, "fix", fixes=n_fix["n"])
            return row

        pmap(fix, jobs, cfg.workers)

        # ---------- 10. Report ----------
        db.update_audit(audit_id, status="done", finished_at=now())
        db.set_progress(audit_id, "fix", "done", detail="Report ready")
        snap = build_snapshot(db, audit_id, cfg.flag_threshold, cfg.review_threshold)
        save_snapshot(snap, *deps.snapshot_dirs)
        return snap
    except Exception as e:  # the job fails visibly; partial data stays in SQLite
        log.exception("audit %s failed", audit_id)
        db.set_progress(audit_id, step, "error", detail=str(e)[:300])
        db.update_audit(audit_id, status="failed", error=str(e)[:1000], finished_at=now())
        raise


def create_audit(db: DB, url: str, brand: str, limit: int) -> Audit:
    a = Audit(url=url, brand=brand, limit=limit)
    db.add(a)
    return a
