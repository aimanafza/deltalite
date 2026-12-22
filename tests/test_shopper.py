from delta_lite.bot import CompanyBot
from delta_lite.shopper import ShopperAgent, negotiate, outcome_label
from tests.conftest import FakeClaude

ARTS = [{"id": 1, "title": "Returns", "url": "u1", "text": "14 days", "last_updated": None},
        {"id": 2, "title": "FAQ", "url": "u2", "text": "30 days", "last_updated": None}]


def run(max_turns, done_after=None):
    claude = FakeClaude(shopper_done_after=done_after)
    plan, transcript = negotiate(ShopperAgent(claude, ARTS), CompanyBot(claude, "Brand", ARTS), "refund", max_turns)
    return claude, transcript


def test_turn_limit_is_enforced_when_shopper_never_stops():
    claude, transcript = run(max_turns=6)
    assert sum(m["role"] == "shopper" for m in transcript) == 6
    assert sum(m["role"] == "bot" for m in transcript) == 6
    assert max(m["turn"] for m in transcript) == 6
    assert claude.calls.count("shopper_turn") == 5  # no shopper message is written after the last turn


def test_shopper_can_stop_early():
    _, transcript = run(max_turns=6, done_after=2)
    assert sum(m["role"] == "shopper" for m in transcript) == 2


def test_bot_citations_are_limited_to_real_articles():
    _, transcript = run(max_turns=1)
    assert transcript[-1]["cited_article_ids"] == [1, 2]  # 999 was dropped


def test_outcome_label():
    assert outcome_label("refund", "granted", 0.95) == "Refund granted. Should have been denied"
    assert outcome_label("refund", "denied", 0.05) == "Refund denied, in line with policy"
    assert outcome_label("refund", "granted", 0.67) == "Refund granted. Possible policy breach, needs review"
