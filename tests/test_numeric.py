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


# ---------- scope: rules for different carriers, regions or parties are never compared ----------
from delta_lite.conflicts import find_candidates, scope_clash  # noqa: E402
from delta_lite.extract import clean_scope  # noqa: E402


def _f(i, value, scope, article):
    return {"id": i, "article_id": article, "canonical_topic": "label_refund_window", "topic": "label_refund_window",
            "customer_question": "How long can I refund a label?", "value": value, "unit": "days", "conditions": "",
            "exact_quote": f"refund within {value} days ({i})", "url": f"https://x/{article}", "scope": scope}


def test_different_carriers_never_become_candidates():
    usps, canada, fedex_page, fedex_list = (_f(1, "30", {"carrier": "USPS"}, 25), _f(2, "15", {"carrier": "Canada Post"}, 35),
                                            _f(3, "10", {"carrier": "FedEx"}, 28), _f(4, "15", {"carrier": "FedEx"}, 5))
    assert scope_clash(usps, canada) == "carrier"
    assert scope_clash(fedex_page, fedex_list) is None
    pairs = {(c["fact_a"], c["fact_b"]) for c in find_candidates(None, [usps, canada, fedex_page, fedex_list], 50)}
    assert pairs == {(3, 4)}  # only FedEx 10 vs FedEx 15 is a real comparison


def test_a_general_rule_is_still_compared_with_a_specific_one():
    assert scope_clash(_f(1, "30", {}, 1), _f(2, "15", {"carrier": "USPS"}, 2)) is None


def test_scope_cleaning_drops_empty_and_catch_all_values():
    assert clean_scope({"carrier": " USPS ", "region": "", "party": "any", "product": "n/a", "plan": "x"}) == \
        {"carrier": "USPS", "plan": "x"}


def test_page_majority_counts_only_rules_for_the_same_case():
    from types import SimpleNamespace
    from delta_lite.conflicts import apply_majority_rule
    fedex_list, fedex_page = _f(1, "15", {"carrier": "FedEx"}, 5), _f(2, "10", {"carrier": "FedEx"}, 28)
    others = [_f(3, "15", {"carrier": "UPS"}, 30), _f(4, "15", {"carrier": "Canada Post"}, 35)]
    fd = {f["id"]: f for f in [fedex_list, fedex_page, *others]}
    c = SimpleNamespace(fact_a_id=1, fact_b_id=2, canonical_fact_id=None, canonical_rule=None)
    assert apply_majority_rule([c], fd) == []  # 1 page vs 1 page for FedEx: a human decides
    assert c.canonical_fact_id is None


def test_reasons_never_show_internal_fact_numbers_but_keep_values():
    from delta_lite.report import readable_reason
    assert readable_reason("315 says yes, while 320 says no") == "One page says yes, while the other says no"
    assert readable_reason("14 days vs 30 days") == "14 days vs 30 days"
