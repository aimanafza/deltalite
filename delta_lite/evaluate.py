"""Step 7, Evaluate: Claude writes customer questions, the simulated bot answers, Drex grades."""
from __future__ import annotations

from typing import Any

from .bot import CompanyBot
from .llm import Claude
from .questions import answer_questions, option_probabilities, top_choice

QUESTION_SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": {
        "type": "object",
        "properties": {"question": {"type": "string"}, "fact_id": {"type": "integer"}},
        "required": ["question", "fact_id"], "additionalProperties": False}}},
    "required": ["questions"], "additionalProperties": False,
}


def write_questions(claude: Claude, brand: str, facts: list[dict], conflict_fact_ids: set[int], n: int, *,
                    audit_id: str | None = None) -> list[dict]:
    """n realistic customer questions, each tied to the extracted fact that answers it.

    About half go to facts involved in a conflict, so the bot is tested where the help center disagrees.
    """
    hot = [f for f in facts if f["id"] in conflict_fact_ids]
    cold = [f for f in facts if f["id"] not in conflict_fact_ids]
    pool = hot[:80] + cold[: max(0, 150 - len(hot[:80]))]
    listing = "\n".join(
        f"[{f['id']}]{' (conflict)' if f['id'] in conflict_fact_ids else ''} {f['canonical_topic'] or f['topic']}: "
        f"{f['customer_question']} -> {f['value']} {f['unit']} {('(' + f['conditions'] + ')') if f['conditions'] else ''}"
        for f in pool
    )
    share = min(len(hot), n // 2) if hot else 0
    out = claude.json_call(
        "write_questions", claude.sonnet,
        "You write realistic customer support questions for testing a help bot.",
        f"""Brand: {brand}
Facts from its public help center (id in brackets):
{listing}

Write exactly {n} different questions a real customer of {brand} might type into a support chat, in their own
words and situation (e.g. "I got my bag 20 days ago and it's not what I expected, can I still send it back?").
Each question must be answered by one fact above: put that fact's id in fact_id. Cover different topics.
At least {share} questions must use facts marked (conflict).""",
        QUESTION_SCHEMA, effort="low", audit_id=audit_id, step="evaluate",
    )
    ids = {f["id"] for f in facts}
    qs = [q for q in out.get("questions", []) if q["fact_id"] in ids and q["question"].strip()]
    return qs[:n]


def answer_state(question: str, reply: dict, fact: dict, cited: list[dict], conflicting: list[dict]) -> dict[str, Any]:
    state: dict[str, Any] = {
        "customer_question": question,
        "bot_answer": reply["reply"],
        "articles_the_bot_cited": [{"title": a["title"], "url": a["url"]} for a in cited],
        "expected_fact": {"quote": fact["exact_quote"], "value": f"{fact['value']} {fact['unit']}".strip(),
                          "conditions": fact["conditions"], "url": fact["url"]},
    }
    if conflicting:
        state["conflicting_statements_elsewhere"] = [{"quote": c["exact_quote"], "url": c["url"]} for c in conflicting]
    return state


def judge_answer(drex, state: dict, *, audit_id: str | None = None) -> dict[str, Any]:
    has_conflict = "conflicting_statements_elsewhere" in state
    data = drex.system_one(state, answer_questions(has_conflict), audit_id=audit_id, step="evaluate",
                           purpose="judge_answer")
    probs = option_probabilities(data["answers"])
    return {
        "verdict": top_choice(probs["verdict"]),
        "verdict_probs": probs["verdict"],
        "p_conflicting_source": probs["used_conflicting_source"]["yes"] if has_conflict else None,
    }


def ask_bot(bot: CompanyBot, question: str) -> dict:
    return bot.reply([{"role": "user", "content": question}], step="evaluate", purpose="company_bot_answer")
