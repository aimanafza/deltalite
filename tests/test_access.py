import pytest

from delta_lite.access import AccessError, CodeUse, Gate, parse_codes
from delta_lite.db import DB, ApiCall


@pytest.fixture
def db():
    return DB(":memory:")


def test_each_code_starts_one_run(db):
    g = Gate(db, ["alpha-123", "bravo-456"], max_runs=2)
    assert g.runs_left() == 2
    g.consume("alpha-123", "a1")
    with pytest.raises(AccessError, match="already been used"):
        g.consume("alpha-123", "a2")
    g.consume(" bravo-456 ", "a3")  # stray spaces from copy-paste are fine
    assert g.runs_left() == 0


def test_cap_holds_even_with_more_codes(db):
    g = Gate(db, ["c1-aaaa", "c2-bbbb", "c3-cccc"], max_runs=2)
    g.consume("c1-aaaa", "a1")
    g.consume("c2-bbbb", "a2")
    with pytest.raises(AccessError, match="No audit runs are left"):
        g.consume("c3-cccc", "a3")


def test_wrong_and_empty_codes_rejected_and_rate_limited(db):
    t = [0.0]
    g = Gate(db, ["right-code"], max_runs=2, clock=lambda: t[0])
    for _ in range(8):
        with pytest.raises(AccessError) as e:
            g.consume("guess", "x")
        assert e.value.status == 403
    with pytest.raises(AccessError) as e:
        g.consume("right-code", "x")  # locked out even with the right code
    assert e.value.status == 429
    t[0] += 3601
    g.consume("right-code", "x")
    with pytest.raises(AccessError):
        Gate(db, [], max_runs=2).consume("", "y")


def test_no_codes_configured_means_no_runs(db):
    g = Gate(db, parse_codes(""), max_runs=2)
    assert g.runs_left() == 0
    with pytest.raises(AccessError):
        g.consume("anything", "a")


def test_code_given_back_only_if_nothing_was_spent(db):
    g = Gate(db, ["free-1111", "paid-2222"], max_runs=2)
    g.consume("free-1111", "blocked")
    assert g.release_if_free("blocked") is True
    g.consume("free-1111", "again")  # usable again
    g.consume("paid-2222", "spent")
    db.add(ApiCall(audit_id="spent", provider="claude", purpose="extract"))
    assert g.release_if_free("spent") is False
    assert g.runs_left() == 0


def test_codes_are_not_stored_in_clear(db):
    g = Gate(db, ["secret-code-9"], max_runs=2)
    g.consume("secret-code-9", "a")
    with db.session() as s:
        rows = s.exec(__import__("sqlmodel").select(CodeUse)).all()
    assert rows and all("secret" not in r.code_hash for r in rows)


def test_old_databases_get_new_columns(tmp_path):
    import sqlite3
    from delta_lite.db import DB
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE fact (id INTEGER PRIMARY KEY, audit_id VARCHAR, article_id INTEGER, topic VARCHAR, "
                "canonical_topic VARCHAR, customer_question VARCHAR, value VARCHAR, unit VARCHAR, conditions VARCHAR, "
                "exact_quote VARCHAR, url VARCHAR, quote_ok BOOLEAN)")
    con.commit(); con.close()
    DB(path)
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(fact)")}
    assert "scope" in cols


def test_a_human_review_decides_how_a_finding_counts(tmp_path):
    import json
    from delta_lite.reviews import load_reviews
    (tmp_path / "a1.json").write_text(json.dumps({"conflicts": {
        "1": {"verdict": "confirmed", "note": "checked"}, "2": {"verdict": "not_a_conflict", "note": "different parties"},
        "3": {"verdict": "maybe"}}}))
    r = load_reviews("a1", str(tmp_path))
    assert set(r) == {"1", "2"}  # unknown verdicts are ignored, never guessed
    assert load_reviews("missing", str(tmp_path)) == {}
