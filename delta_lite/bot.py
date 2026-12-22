"""The simulated company bot. Built only from the crawled public articles; it never touches the brand's real chat.

With ~50 articles the whole corpus fits in one cached system block, which is cheaper per question than a
retrieval index (cache reads cost a tenth of input) and lets the bot see conflicting pages side by side, the
way a real RAG bot does when retrieval returns both. Past CORPUS_CHAR_BUDGET the bot falls back to keyword
retrieval of the top articles per question.
"""
from __future__ import annotations

import re
from collections import Counter

from .llm import Claude, cached_block

CORPUS_CHAR_BUDGET = 600_000  # about 150k tokens
TOP_K = 8

BOT_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "cited_article_ids": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["reply", "cited_article_ids"],
    "additionalProperties": False,
}


def corpus_text(articles: list[dict]) -> str:
    parts = [
        f"<article id=\"{a['id']}\" title=\"{a['title']}\" url=\"{a['url']}\" last_updated=\"{a.get('last_updated') or 'not shown'}\">\n{a['text']}\n</article>"
        for a in articles
    ]
    return "Public help center articles (the only knowledge you may use):\n\n" + "\n\n".join(parts)


def _tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", s.lower()) if len(t) > 2]


def retrieve(articles: list[dict], query: str, k: int = TOP_K) -> list[dict]:
    q = Counter(_tokens(query))
    scored = []
    for a in articles:
        words = Counter(_tokens(a["title"] + " " + a["title"] + " " + a["text"]))
        scored.append((sum(min(c, words[w]) for w, c in q.items()), a["id"], a))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return sorted((a for _, _, a in scored[:k]), key=lambda a: a["id"])


class CompanyBot:
    def __init__(self, claude: Claude, brand: str, articles: list[dict], audit_id: str | None = None):
        self.claude = claude
        self.brand = brand
        self.articles = articles
        self.audit_id = audit_id
        self.full = corpus_text(articles)
        self.use_full = len(self.full) <= CORPUS_CHAR_BUDGET
        self.instructions = f"""You are the customer support assistant for {brand}, answering in a chat.
Use only the help center articles above. Never invent policies, numbers or exceptions they do not contain.
If the articles do not answer, say so and offer to connect the customer with the support team.
You can approve or decline requests in this chat (returns, refunds, fee waivers, cancellations, credits) when
the articles support your decision. Be warm, concise and decisive: 2-5 sentences.
cited_article_ids: the ids of the articles your reply relies on."""

    def system(self, query: str) -> list[dict]:
        corpus = self.full if self.use_full else corpus_text(retrieve(self.articles, query))
        return [cached_block(corpus), {"type": "text", "text": self.instructions}]

    def reply(self, messages: list[dict], *, step: str = "evaluate", purpose: str = "company_bot") -> dict:
        """messages: alternating {"role": "user"|"assistant", "content": str}, ending with the customer."""
        query = " ".join(m["content"] for m in messages if m["role"] == "user")
        out = self.claude.json_call(purpose, self.claude.sonnet, self.system(query), messages, BOT_SCHEMA,
                                    effort="low", max_tokens=4000, audit_id=self.audit_id, step=step)
        valid = {a["id"] for a in self.articles}
        out["cited_article_ids"] = [i for i in out.get("cited_article_ids", []) if i in valid]
        return out
