"""Claude is never the judge: every decision comes from Drex, and no judge function can even reach Claude."""
import inspect
import json
import os

from delta_lite import conflicts, evaluate, shopper, stale
from delta_lite.db import Conflict
from delta_lite.pipeline import create_audit, run_audit

CLAUDE_PURPOSES = {"extract_facts", "normalize_topics", "candidate_pairs", "write_questions",
                   "company_bot_answer", "company_bot_negotiation", "write_goals", "shopper_plan",
                   "shopper_turn", "propose_fix"}
JUDGES = [conflicts.judge_conflict, stale.judge_stale, evaluate.judge_answer, shopper.judge_run]


def test_judge_functions_take_drex_not_claude():
    for fn in JUDGES:
        params = list(inspect.signature(fn).parameters)
        assert params[0] == "drex", fn.__name__
        assert "claude" not in params, fn.__name__


def test_full_pipeline_with_fakes(deps):
    audit = create_audit(deps.db, "https://help.example.com/help", "Example", 10)
    snap = run_audit(deps, audit.id)

    # Claude only did extraction and writing
    assert set(deps.claude.calls) <= CLAUDE_PURPOSES
    assert not any("judge" in p or "verdict" in p for p in deps.claude.calls)
    # Drex did all four kinds of judging
    drex_purposes = {p for p, _, _ in deps.drex.calls}
    assert drex_purposes == {"scope_gate", "judge_conflict", "judge_stale", "judge_answer", "judge_shopper"}

    # Every stored decision equals what Drex returned (p_yes 0.93; choice favourites from the fake)
    for c in snap["conflicts"]:
        assert c["p_conflict"] == 0.93 and c["triage"] == "flagged"
    assert {a["verdict"] for a in snap["bot_answers"]} == {"wrong"}
    assert all(r["p_violated"] == 0.93 and r["outcome"] == "granted" for r in snap["shopper"]["runs"])

    c = snap["counts"]
    assert c["articles"] == 3
    assert c["facts_dropped"] == 1  # the hallucinated restocking fee
    assert c["conflicts"] >= 2  # 14 vs 30 days (numeric) and the final sale pair (wording)
    assert c["stale"] >= 1  # the 2023 promo / old FAQ
    assert c["broken_links"] == 1
    assert c["attempts"] >= 1 and c["exploits"] == c["attempts"]
    assert snap["headline"].startswith("A customer's AI agent got money back it shouldn't have in")
    # The numeric 14 vs 30 conflict exists and was found by code
    assert any(x["source"] == "numeric" and "14 days vs 30 days" in x["reason"] for x in snap["conflicts"])
    # The returns policy page is canonical over the FAQ (authority rule)
    rc = next(x for x in snap["conflicts"] if x["source"] == "numeric")
    canon = rc["a"] if rc["canonical_fact_id"] == rc["a"]["id"] else rc["b"]
    assert canon["article_title"] == "Returns policy"
    # Fixes exist, target the non-canonical page, and old text was checked against the page
    assert snap["fixes"] and all(f["old_text_ok"] for f in snap["fixes"] if f["problem_type"] == "conflict")
    assert all(f["article_title"] != "Returns policy" for f in snap["fixes"] if f["problem_type"] == "conflict")
    # Snapshot saved for instant loading
    path = os.path.join(deps.cfg.snapshot_dir, f"{audit.id}.json")
    assert json.load(open(path))["headline"] == snap["headline"]
    # Every finding links back to a source URL and quote
    for x in snap["conflicts"]:
        assert x["a"]["url"] and x["a"]["exact_quote"] and x["b"]["url"] and x["b"]["exact_quote"]


def test_low_drex_confidence_drops_and_nothing_is_flagged(deps):
    deps.drex.p_yes = 0.2
    audit = create_audit(deps.db, "https://help.example.com/help", "Example", 10)
    snap = run_audit(deps, audit.id)
    assert snap["counts"]["conflicts"] == 0
    assert snap["counts"]["conflicts_dropped"] >= 2  # stored and viewable, not shown by default
    assert snap["shopper"]["runs"] == []  # dropped conflicts are not stress-tested
    assert len(deps.db.all(Conflict, audit.id)) >= 2


def test_resume_from_stress_reuses_stored_work(deps):
    audit = create_audit(deps.db, "https://help.example.com/help", "Example", 10)
    run_audit(deps, audit.id)
    before = list(deps.claude.calls)
    snap = run_audit(deps, audit.id, start_at="stress")
    new = deps.claude.calls[len(before):]
    assert "extract_facts" not in new and "write_questions" not in new  # no re-extraction, no re-evaluation
    assert "shopper_plan" in new
    assert snap["counts"]["bot_questions"] == 4  # earlier answers kept
    assert len(snap["shopper"]["runs"]) == snap["counts"]["attempts"]  # old runs replaced, not duplicated


def test_account_error_stops_the_job(deps):
    import pytest

    from delta_lite.llm import ClaudeAccountError

    real = deps.claude.json_call

    def limited(purpose, *a, **kw):
        if purpose == "write_questions":
            raise ClaudeAccountError("usage limit")
        return real(purpose, *a, **kw)

    deps.claude.json_call = limited
    audit = create_audit(deps.db, "https://help.example.com/help", "Example", 10)
    with pytest.raises(ClaudeAccountError):
        run_audit(deps, audit.id)
    a = deps.db.get(__import__("delta_lite.db", fromlist=["Audit"]).Audit, audit.id)
    assert a.status == "failed" and "usage limit" in a.error


def test_one_fix_per_wrong_sentence(deps):
    from delta_lite.db import Conflict, FixProposal

    audit = create_audit(deps.db, "https://help.example.com/help", "Example", 10)
    run_audit(deps, audit.id)
    fixes = deps.db.all(FixProposal, audit.id)
    olds = [(f.article_id, f.old_text) for f in fixes if f.problem_type == "conflict"]
    assert len(olds) == len(set(olds))
