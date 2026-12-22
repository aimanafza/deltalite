import json

import httpx
import pytest

from delta_lite.conflicts import judge_conflict
from delta_lite.db import ApiCall
from delta_lite.scorer import DrexClient, DrexError
from delta_lite.questions import CONFLICT_QUESTIONS, expected_rating, option_probabilities

RESPONSE = {
    "model": "drex-max-v2",
    "answers": {
        "is_conflict": {"type": "noul", "noul": 0.91, "confidence": 0.91},
        "risk_type": {"type": "choice", "choice": "money", "confidence": 0.7,
                      "probabilities": {"money": 0.7, "legal": 0.2, "minor": 0.1}},
        "severity": {"type": "score", "score": 3.1, "legend": [], "confidence": 0.5,
                     "probabilities": {"0": 0.0, "1": 0.1, "2": 0.2, "3": 0.5, "4": 0.2}},
    },
    "usage": {"input_tokens": 1000, "output_tokens": 3},
    "evaluation_time_ms": 412,
    "request_id": "req_1",
}


def test_parse_every_option():
    p = option_probabilities(RESPONSE["answers"])
    assert p["is_conflict"] == {"yes": 0.91, "no": pytest.approx(0.09)}
    assert p["risk_type"] == {"money": 0.7, "legal": 0.2, "minor": 0.1}
    assert p["severity"] == {"1": 0.0, "2": 0.1, "3": 0.2, "4": 0.5, "5": 0.2}  # levels 0-4 -> ratings 1-5
    assert expected_rating(p["severity"]) == pytest.approx(3.8)


def test_unknown_type_raises():
    with pytest.raises(ValueError):
        option_probabilities({"x": {"type": "mystery"}})


def client(db, handler, **kw):
    return DrexClient("nace_sk_test", db, http=httpx.Client(transport=httpx.MockTransport(handler)),
                      sleep=lambda s: None, **kw)


GATE = {"model": "drex-max-v2", "answers": {"same_situation": {"type": "noul", "noul": 0.9, "confidence": 0.9}},
        "usage": {"input_tokens": 200}, "evaluation_time_ms": 90}


def test_request_shape_and_logging(db):
    seen = []

    def handler(req):
        body = json.loads(req.content)
        seen.append({"url": str(req.url), "auth": req.headers["authorization"], "body": body})
        return httpx.Response(200, json=GATE if "same_situation" in body["questions"] else RESPONSE)

    out = judge_conflict(client(db, handler), {"statement_a": {}, "statement_b": {}}, audit_id="a1")
    gate, judge = seen
    assert set(gate["body"]["questions"]) == {"same_situation"}  # the scope gate is asked first, on its own
    assert judge["url"] == "https://console.nace.ai/v1/systemone"
    assert judge["auth"] == "Bearer nace_sk_test"
    assert judge["body"]["model"] == "drex-max-v2"
    assert set(judge["body"]["questions"]) == {"is_conflict", "risk_type", "severity"}
    assert judge["body"]["questions"]["risk_type"]["criteria"] == CONFLICT_QUESTIONS["risk_type"]["criteria"]
    assert isinstance(judge["body"]["questions"]["severity"]["criteria"], list)
    assert out["p_conflict"] == 0.91 and out["risk_type"] == "money" and out["p_same_situation"] == 0.9
    rows = db.all(ApiCall, "a1")
    assert [r.provider for r in rows] == ["drex", "drex"]
    row = [r for r in rows if r.input_tokens == 1000][0]
    assert row.cost_usd == pytest.approx(1000 * 0.04 / 1e6)
    assert row.latency_ms == 412


def test_different_situations_never_reach_the_conflict_question(db):
    asked = []

    def handler(req):
        body = json.loads(req.content)
        asked.append(set(body["questions"]))
        gate = {**GATE, "answers": {"same_situation": {"type": "noul", "noul": 0.1, "confidence": 0.9}}}
        return httpx.Response(200, json=gate)

    out = judge_conflict(client(db, handler), {"statement_a": {}, "statement_b": {}}, audit_id="a2")
    assert asked == [{"same_situation"}]
    assert out["p_conflict"] == 0.0 and out["p_same_situation"] == 0.1


def test_retries_429_then_succeeds(db):
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"retry-after-ms": "1000"}, json={"error": {"type": "rate_limit_error"}})
        return httpx.Response(200, json=RESPONSE)

    client(db, handler).system_one({}, CONFLICT_QUESTIONS)
    assert len(calls) == 3


def test_500_is_retried_once_then_fails_and_is_logged(db):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(500, json={"error": {"type": "internal_error", "message": "boom"}})

    with pytest.raises(DrexError):
        client(db, handler).system_one({}, CONFLICT_QUESTIONS, audit_id="a2")
    assert len(calls) == 2
    [row] = db.all(ApiCall, "a2")
    assert row.error and "500" in row.error


def test_422_is_not_retried(db):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(422, json={"error": {"type": "invalid_request_error", "message": "bad"}})

    with pytest.raises(DrexError):
        client(db, handler).system_one({}, CONFLICT_QUESTIONS)
    assert len(calls) == 1
