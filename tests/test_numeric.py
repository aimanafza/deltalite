from delta_lite.conflicts import find_candidates, numeric_difference, parse_quantity
from tests.conftest import FakeClaude


def f(id_, value, unit, topic="return_window", quote=None):
    return {"id": id_, "canonical_topic": topic, "value": value, "unit": unit, "customer_question": "q",
            "conditions": "", "exact_quote": quote or f"quote {id_}", "url": f"https://x/{id_}"}


def test_parse_quantities():
    assert parse_quantity("30", "days").amount == 30
    assert parse_quantity("2", "weeks").amount == 14
    assert parse_quantity("48", "hours").amount == 2
    assert parse_quantity("$9.95", "").dimension == "money:usd"
    assert parse_quantity("20%", "").dimension == "percent"
    assert parse_quantity("thirty", "days").amount == 30
    assert parse_quantity("yes", "text") is None
    assert parse_quantity("30", "") is None  # a bare number with no unit is not comparable


def test_different_durations_conflict():
    assert numeric_difference(f(1, "14", "days"), f(2, "30", "days")) == "14 days vs 30 days"


def test_same_duration_in_other_units_is_not_a_conflict():
    assert numeric_difference(f(1, "2", "weeks"), f(2, "14", "days")) is None


def test_different_dimensions_are_not_compared():
    assert numeric_difference(f(1, "14", "days"), f(2, "14", "USD")) is None


def test_currencies_are_not_mixed():
    assert numeric_difference(f(1, "10", "USD"), f(2, "12", "EUR")) is None


def test_numeric_candidates_need_no_claude():
    claude = FakeClaude()
    facts = [f(1, "14", "days"), f(2, "30", "days"), f(3, "2", "weeks")]
    cands = find_candidates(claude, facts, max_candidates=10)
    pairs = {(c["fact_a"], c["fact_b"]) for c in cands}
    assert pairs == {(1, 2), (2, 3)}
    assert all(c["source"] == "numeric" for c in cands)
    assert claude.calls == []


def test_identical_quotes_are_skipped():
    facts = [f(1, "14", "days", quote="Same text"), f(2, "30", "days", quote="same  text")]
    assert find_candidates(FakeClaude(), facts, 10) == []


def test_candidate_cap():
    facts = [f(i, str(i), "days") for i in range(1, 8)]
    assert len(find_candidates(FakeClaude(), facts, max_candidates=5)) == 5


def test_majority_rule_picks_the_value_most_pages_state():
    from delta_lite.conflicts import apply_majority_rule
    from delta_lite.db import Conflict

    fd = {1: {**f(1, "24", "hours"), "article_id": 10}, 2: {**f(2, "48", "hours"), "article_id": 11},
          3: {**f(3, "48", "hours"), "article_id": 12}, 4: {**f(4, "2", "days"), "article_id": 13}}
    c = Conflict(audit_id="x", fact_a_id=1, fact_b_id=2, source="numeric")
    assert apply_majority_rule([c], fd) == [c]
    assert c.canonical_fact_id == 2 and "3 pages vs 1" in c.canonical_rule  # "2 days" counts as 48 hours
    tie = Conflict(audit_id="x", fact_a_id=1, fact_b_id=2, source="numeric")
    assert apply_majority_rule([tie], {1: fd[1], 2: fd[2]}) == []


def test_majority_rule_ignores_wording_conflicts():
    from delta_lite.conflicts import apply_majority_rule
    from delta_lite.db import Conflict

    fd = {1: {**f(1, "yes", "text"), "article_id": 10}, 2: {**f(2, "no", "text"), "article_id": 11},
          3: {**f(3, "no", "text"), "article_id": 12}}
    assert apply_majority_rule([Conflict(audit_id="x", fact_a_id=1, fact_b_id=2, source="wording")], fd) == []
