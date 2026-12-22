"""Step 2, Extract facts (Claude Haiku), with code-checked quotes."""
from __future__ import annotations

import re
import unicodedata

from .llm import Claude, cached_block

# Who or what a rule is for. Two rules with different scopes (USPS vs Canada Post, buyer vs seller) never conflict.
SCOPE_KEYS = ("carrier", "region", "party", "product", "plan")

FACT_SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "customer_question": {"type": "string"},
                    "value": {"type": "string"},
                    "unit": {"type": "string"},
                    "conditions": {"type": "string"},
                    "scope": {
                        "type": "object",
                        "properties": {k: {"type": "string"} for k in SCOPE_KEYS},
                        "required": list(SCOPE_KEYS),
                        "additionalProperties": False,
                    },
                    "exact_quote": {"type": "string"},
                },
                "required": ["topic", "customer_question", "value", "unit", "conditions", "scope", "exact_quote"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["facts"],
    "additionalProperties": False,
}

EXTRACT_SYSTEM = """You extract customer-facing policy facts from one help center article.
A fact is something a customer might ask support about and act on: time windows, deadlines, fees, prices,
percentages, commission rates, eligibility rules, what can or cannot be returned or refunded, who pays, limits.

For each fact return:
- topic: a short normalized snake_case name for what the fact is about, generic enough that the same fact on
  another page gets the same name (e.g. "refund_window", "return_shipping_fee", "final_sale_returnable",
  "buyer_protection_fee", "cancellation_window").
- customer_question: the plain question a customer would ask, e.g. "How long do I have to return an item?"
- value: the answer in a few words. For numbers, only the number ("30", "4.99", "20"). For yes/no rules, "yes" or "no".
- unit: days, hours, weeks, months, years, USD, EUR, GBP, percent, items, or text when there is no unit.
- conditions: when the fact applies or stops applying ("only for items bought with Return Guarantee"), or "".
- scope: who or what the rule is limited to, from the article (its title counts: a page titled "FedEx Shipping
  Labels" is about FedEx). Fill each field with a short name, or "" when the rule is not limited that way:
  carrier (USPS, FedEx, Canada Post, Royal Mail...), region (US, UK, EU, Canada, domestic, international...),
  party (buyer, seller, or who pays: "Etsy", "seller"), product (a product, feature or item type, e.g. "shipping
  label", "Etsy Ads", "digital download"), plan (a subscription tier or programme, e.g. "Plus", "Purchase
  Protection"). When one sentence lists different values per carrier or region, write one fact per carrier or
  region, each with its own scope and the same exact_quote.
- exact_quote: the sentence or phrase that states the fact, copied character for character from the article.
  Do not fix typos, change punctuation or join sentences. If you cannot copy it exactly, leave the fact out.

Return at most 15 facts, the most consequential first. Skip navigation text, marketing and anything that is
not a rule or number a customer could rely on. If the article has no such facts, return an empty list."""


def normalize(s: str) -> str:
    """Whitespace, Unicode compatibility forms, curly quotes and dashes are normalised; nothing else."""
    s = unicodedata.normalize("NFKC", s)
    s = s.translate(str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                                   "–": "-", "—": "-", " ": " ", "​": "", "‌": ""}))
    return re.sub(r"\s+", " ", s).strip().lower()


def quote_in_text(quote: str, text: str) -> bool:
    """True only if the quote appears verbatim (after whitespace/typography normalisation) in the article."""
    q = normalize(quote)
    return len(q) >= 8 and q in normalize(text)


def clean_scope(scope: dict | None) -> dict:
    """Keep only the known keys with a real value. "", "any", "all", "n/a" mean not limited that way."""
    out = {}
    for k in SCOPE_KEYS:
        v = re.sub(r"\s+", " ", str((scope or {}).get(k) or "")).strip()
        if v and v.lower() not in ("any", "all", "n/a", "none", "general", "-"):
            out[k] = v
    return out


def extract_facts(claude: Claude, title: str, url: str, text: str, *, audit_id: str | None = None) -> list[dict]:
    """Returns facts with `quote_ok` set by code. Callers keep only quote_ok facts for every later step."""
    out = claude.json_call(
        "extract_facts", claude.haiku,
        [{"type": "text", "text": EXTRACT_SYSTEM}],
        [{"role": "user", "content": [
            {"type": "text", "text": f"<article title=\"{title}\" url=\"{url}\">\n{text}\n</article>",
             "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "Extract the facts from this article."},
        ]}],
        FACT_SCHEMA, effort="low", audit_id=audit_id, step="extract",
    )
    facts = []
    for f in out.get("facts", []):
        scope = clean_scope(f.pop("scope", None))
        f = {k: (v or "").strip() for k, v in f.items()}
        f["scope"] = scope
        f["topic"] = re.sub(r"[^a-z0-9_]+", "_", f["topic"].lower()).strip("_") or "other"
        f["url"] = url
        f["quote_ok"] = quote_in_text(f["exact_quote"], text)
        facts.append(f)
    return facts


__all__ = ["extract_facts", "clean_scope", "SCOPE_KEYS", "quote_in_text", "normalize", "FACT_SCHEMA", "cached_block"]
