"""Step 9, Remediate (Claude Sonnet): propose an edit for each confirmed problem. The canonical value is chosen
by a code rule (conflicts.pick_canonical) before Claude sees it; Claude only writes the new text."""
from __future__ import annotations

from .extract import quote_in_text
from .llm import Claude

FIX_SCHEMA = {
    "type": "object",
    "properties": {"old_text": {"type": "string"}, "new_text": {"type": "string"}, "reason": {"type": "string"}},
    "required": ["old_text", "new_text", "reason"],
    "additionalProperties": False,
}

FIX_SYSTEM = """You edit help center articles so they agree with the canonical policy. Minimal edits only:
change the fewest words needed, keep the article's tone, never add new policy.
old_text: the exact sentence(s) to replace, copied character for character from the article.
new_text: the replacement. reason: one plain line a content editor would understand."""


def propose_conflict_fix(claude: Claude, article: dict, wrong: dict, canonical: dict, rule: str, *,
                         audit_id: str | None = None) -> dict:
    out = claude.json_call(
        "propose_fix", claude.sonnet, FIX_SYSTEM,
        f"""Article to change: "{article['title']}" ({article['url']})
<article>
{article['text']}
</article>

This statement disagrees with the canonical policy: "{wrong['exact_quote']}"
Canonical policy (from {canonical['url']}, chosen by rule: {rule}): "{canonical['exact_quote']}"
{('Conditions: ' + canonical['conditions']) if canonical['conditions'] else ''}

Rewrite the disagreeing statement so this article matches the canonical policy.""",
        FIX_SCHEMA, effort="low", max_tokens=4000, audit_id=audit_id, step="fix",
    )
    out["old_text_ok"] = quote_in_text(out["old_text"], article["text"])
    return out


def propose_stale_fix(claude: Claude, article: dict, fact_quote: str, reasons: list[str], today: str, *,
                      audit_id: str | None = None) -> dict:
    out = claude.json_call(
        "propose_fix", claude.sonnet, FIX_SYSTEM,
        f"""Article to change: "{article['title']}" ({article['url']}), last updated {article.get('last_updated') or 'unknown'}.
Today is {today}.
<article>
{article['text']}
</article>

This statement is likely out of date: "{fact_quote}"
Signals: {'; '.join(reasons)}

Rewrite it so it no longer states something time-bound as current. Do not invent new dates, prices or terms:
remove the expired part, or make it point readers to the current terms.""",
        FIX_SCHEMA, effort="low", max_tokens=4000, audit_id=audit_id, step="fix",
    )
    out["old_text_ok"] = quote_in_text(out["old_text"], article["text"])
    return out
