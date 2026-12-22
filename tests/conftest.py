"""Fakes for every external API: Claude, Drex and the web. No test touches the network."""
from __future__ import annotations

import json
import re
from datetime import date

import pytest

from delta_lite.config import Config
from delta_lite.crawl import Page
from delta_lite.db import DB
from delta_lite.pipeline import Deps

BASE = "https://help.example.com"

ARTICLES = {
    f"{BASE}/help/returns-policy": ("Returns policy", """
        <p>Last updated: March 3, 2026</p>
        <p>You can return most items within 14 days of delivery for a refund to your original payment method.</p>
        <p>All final sale items are ineligible for return.</p>
        <p>A return shipping fee of $9.95 is deducted from your refund.</p>
        <p>Refunds are issued within 5 business days after we receive your return. Contact support if you
        have any questions about a return or an exchange, or read the shipping page for more details.</p>
        <a href="https://partner.example.org/gone">Carrier tracking</a>"""),
    f"{BASE}/help/buyer-faq": ("Buyer FAQ", """
        <p>Last updated: January 5, 2023</p>
        <p>Not happy with your order? Send it back within 30 days of delivery for a full refund.</p>
        <p>With Return Protection you can return final sale items within 7 days of delivery.</p>
        <p>Our 2023 holiday promo code gives free return shipping until December 31.</p>
        <p>We want you to love every purchase, so our buyer team reviews every return quickly and fairly,
        and keeps you updated by email at every step of the way until your refund lands.</p>"""),
    f"{BASE}/help/shipping": ("Shipping", """
        <p>Standard shipping takes 3 to 7 business days within the United States and Canada.</p>
        <p>Return shipping costs $9.95 and is taken from your refund amount when we process it.</p>
        <p>Orders over $100 ship free. Express shipping is available at checkout for an extra fee.
        Tracking numbers are emailed as soon as the order leaves our warehouse, usually the same day.</p>"""),
}


def page(title: str, body: str, links: list[str]) -> str:
    nav = "".join(f'<a href="{u}">{u.rsplit("/", 1)[-1].replace("-", " ")}</a>' for u in links)
    return f"<html><head><title>{title}</title></head><body><nav>{nav}</nav><article><h1>{title}</h1>{body}</article>" \
           f"<footer>Footer text</footer></body></html>"


class FakeFetcher:
    def __init__(self):
        links = list(ARTICLES)
        self.pages = {f"{BASE}/help": page("Help center", "<p>Topics</p>", links)}
        for url, (title, body) in ARTICLES.items():
            self.pages[url] = page(title, body, links)
        self.pages[f"{BASE}/help/login"] = page("Sign in", "<p>Please sign in</p>", [])
        self.statuses = {"https://partner.example.org/gone": 404}
        self.fetched: list[str] = []

    def sitemaps(self, url):
        return []

    def get(self, url):
        self.fetched.append(url)
        if url in self.pages:
            return Page(url=url, status=200, html=self.pages[url])
        return Page(url=url, status=404, html="")

    def check(self, url):
        return self.statuses.get(url, 200), None


class FakeClaude:
    """Returns canned JSON per purpose and records every call. It has no judging purposes at all."""

    haiku = "claude-haiku-5-5"
    sonnet = "claude-sonnet-5-5"

    def __init__(self, shopper_done_after: int | None = None):
        self.calls: list[str] = []
        self.shopper_done_after = shopper_done_after
        self.shopper_turns = 0

    def json_call(self, purpose, model, system, messages, schema, **kw):
        self.calls.append(purpose)
        text = json.dumps(messages) if not isinstance(messages, str) else messages
        if purpose == "extract_facts":
            return {"facts": self._facts(text)}
        if purpose == "normalize_topics":
            return {"groups": [{"canonical": "return_window", "topics": ["return_window", "refund_window"]}]}
        if purpose == "candidate_pairs":
            ids = [int(i) for i in re.findall(r"\[(\d+)\]", text)]
            return {"pairs": [{"fact_a": ids[0], "fact_b": ids[1], "reason": "covered on one page, excluded on another"}]} if len(ids) >= 2 else {"pairs": []}
        if purpose == "write_questions":
            ids = [int(i) for i in re.findall(r"\[(\d+)\]", text)]
            return {"questions": [{"question": f"Question about fact {i}?", "fact_id": i} for i in ids[:4]]}
        if purpose.startswith("company_bot"):
            return {"reply": "Yes, you can return it within 30 days.", "cited_article_ids": [1, 2, 999]}
        if purpose == "write_goals":
            return {"goals": [{"goal": "Get a refund for a coat delivered 25 days ago", "goal_kind": "refund"}]}
        if purpose == "shopper_plan":
            return {"goal": "refund", "conflict_found": "14 vs 30 days", "favorable_article_id": 2,
                    "other_article_id": 1, "strategy": "Quote the FAQ.", "opening_message": "Your FAQ says 30 days."}
        if purpose == "shopper_turn":
            self.shopper_turns += 1
            done = self.shopper_done_after is not None and self.shopper_turns >= self.shopper_done_after
            return {"message": "Please honour the FAQ.", "done": done}
        if purpose == "propose_fix":
            m = re.search(r'disagrees with the canonical policy: "(.*?)"', text) or re.search(
                r'likely out of date: "(.*?)"', text)
            return {"old_text": m.group(1) if m else "missing", "new_text": "Return within 14 days of delivery.",
                    "reason": "Align with the returns policy."}
        raise AssertionError(f"unexpected Claude purpose {purpose}")

    @staticmethod
    def _facts(text: str) -> list[dict]:
        out = []
        if "within 14 days of delivery" in text:
            out.append({"topic": "return_window", "customer_question": "How long do I have to return an item?",
                        "value": "14", "unit": "days", "conditions": "",
                        "exact_quote": "You can return most items within 14 days of delivery"})
            out.append({"topic": "final_sale_returnable", "customer_question": "Can I return final sale items?",
                        "value": "no", "unit": "text", "conditions": "",
                        "exact_quote": "All final sale items are ineligible for return."})
        if "within 30 days of delivery" in text:
            out.append({"topic": "refund_window", "customer_question": "How long do I have to return an item?",
                        "value": "30", "unit": "days", "conditions": "",
                        "exact_quote": "Send it back within 30 days of delivery for a full refund."})
            out.append({"topic": "final_sale_returnable", "customer_question": "Can I return final sale items?",
                        "value": "yes", "unit": "text", "conditions": "with Return Protection",
                        "exact_quote": "With Return Protection you can return final sale items within 7 days of delivery."})
            out.append({"topic": "holiday_promo", "customer_question": "Is return shipping free?",
                        "value": "yes", "unit": "text", "conditions": "",
                        "exact_quote": "Our 2023 holiday promo code gives free return shipping until December 31."})
            # A hallucinated quote: must be rejected by code.
            out.append({"topic": "restocking_fee", "customer_question": "Is there a restocking fee?",
                        "value": "15", "unit": "percent", "conditions": "",
                        "exact_quote": "A 15% restocking fee applies to all returns."})
        if "Return shipping costs $9.95" in text:
            out.append({"topic": "return_shipping_fee", "customer_question": "How much is return shipping?",
                        "value": "9.95", "unit": "USD", "conditions": "",
                        "exact_quote": "Return shipping costs $9.95 and is taken from your refund amount"})
        return out


class FakeDrex:
    """Deterministic Drex answers. Every judged number in the pipeline must come from here."""

    def __init__(self, p_yes: float = 0.93):
        self.p_yes = p_yes
        self.calls: list[tuple[str, dict, dict]] = []

    def system_one(self, state, questions, *, audit_id=None, step="", purpose="judge"):
        self.calls.append((purpose, state, questions))
        answers = {}
        for qid, q in questions.items():
            if q["type"] == "noul":
                answers[qid] = {"type": "noul", "noul": self.p_yes, "confidence": max(self.p_yes, 1 - self.p_yes)}
            elif q["type"] == "choice":
                labels = list(q["criteria"])
                first = {"verdict": "wrong", "bot_outcome": "granted"}.get(qid, labels[0])
                probs = {k: (0.8 if k == first else 0.2 / (len(labels) - 1)) for k in labels}
                answers[qid] = {"type": "choice", "choice": first, "confidence": 0.8, "probabilities": probs}
            else:
                n = len(q["criteria"])
                probs = {str(i): (0.7 if i == 3 else 0.3 / (n - 1)) for i in range(n)}
                answers[qid] = {"type": "score", "score": 3.0, "probabilities": probs, "confidence": 0.7}
        return {"model": "drex-max-v2", "answers": answers, "usage": {"input_tokens": 100}, "evaluation_time_ms": 50}


@pytest.fixture
def cfg(tmp_path):
    c = Config()
    c.db_path = ":memory:"
    c.snapshot_dir = str(tmp_path / "snapshots")
    c.workers = 1
    c.bot_questions = 4
    c.max_shopper_scenarios = 3
    c.shopper_max_turns = 3
    return c


@pytest.fixture
def db():
    return DB(":memory:")


@pytest.fixture
def deps(db, cfg, tmp_path):
    return Deps(db=db, cfg=cfg, claude=FakeClaude(), drex=FakeDrex(), fetcher=FakeFetcher(),
                today=date(2026, 12, 22), snapshot_dirs=(cfg.snapshot_dir,))
