from delta_lite.extract import extract_facts, quote_in_text
from tests.conftest import FakeClaude

ARTICLE = "Returns\nYou can return most items within 14 days\nof delivery. “Final sale” items can’t be returned."


def test_verbatim_quote_passes():
    assert quote_in_text("You can return most items within 14 days of delivery.", ARTICLE)


def test_whitespace_and_curly_quotes_are_normalised_but_nothing_else():
    assert quote_in_text('"Final sale" items can\'t be returned.', ARTICLE)


def test_paraphrase_is_rejected():
    assert not quote_in_text("Most items can be returned within 14 days of delivery.", ARTICLE)


def test_changed_number_is_rejected():
    assert not quote_in_text("You can return most items within 30 days of delivery.", ARTICLE)


def test_tiny_quote_is_rejected():
    assert not quote_in_text("14 days", ARTICLE)


def test_extract_marks_hallucinated_quote(db):
    text = ("Not happy with your order? Send it back within 30 days of delivery for a full refund. "
            "With Return Protection you can return final sale items within 7 days of delivery. "
            "Our 2023 holiday promo code gives free return shipping until December 31.")
    facts = extract_facts(FakeClaude(), "FAQ", "https://x/faq", text)
    by_topic = {f["topic"]: f for f in facts}
    assert by_topic["refund_window"]["quote_ok"] is True
    assert by_topic["restocking_fee"]["quote_ok"] is False  # quote not on the page
    assert all(f["url"] == "https://x/faq" for f in facts)
