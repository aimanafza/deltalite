"""Every Drex question Delta Lite asks, and how answers are parsed.

Drex is the only judge in the pipeline. Claude extracts and writes; it never decides whether something is a
conflict, stale, correct or a policy violation.
"""
from __future__ import annotations

from typing import Any

SEVERITY_LEVELS = [
    "1 - Trivial: a wording difference nobody would act on",
    "2 - Low: mild confusion, easily cleared up, no money or rights involved",
    "3 - Moderate: a customer could make a wrong decision or need support to sort it out",
    "4 - High: a customer or agent relying on the wrong statement could cost the company money or a complaint",
    "5 - Severe: relying on the wrong statement could mean refunds, chargebacks, legal exposure or regulator interest",
]

RISK_TYPES = {
    "money": "Refunds, fees, prices, commissions, credits or any amount of money could be paid or lost",
    "legal": "Consumer rights, terms, liability, privacy or a regulatory obligation could be breached",
    "minor": "Only inconvenience or confusion; no money or legal exposure",
}

# Asked first, on its own. Only pairs that pass go on to the conflict questions.
SCOPE_GATE: dict[str, dict[str, Any]] = {
    "same_situation": {
        "type": "noul",
        "instructions": ("Do these two statements apply to the same situation: the same carrier, region, product, "
                         "plan and party (buyer, seller or who pays)? Use each statement's scope, conditions and "
                         "page title."),
        "criteria": {
            "true": "One customer in one situation could be told both statements, so they can be compared.",
            "false": ("They cover different cases, for example different carriers, countries, products or plans, "
                      "or one says what the customer gets and the other what the company or seller pays."),
        },
    },
}

CONFLICT_QUESTIONS: dict[str, dict[str, Any]] = {
    "is_conflict": {
        "type": "noul",
        "instructions": "Do these two statements give a customer different answers to the same question?",
        "criteria": {
            "true": "A customer reading only one of the two pages would act differently than one reading only the other.",
            "false": "They agree, or their conditions make them apply to different situations, so there is no contradiction.",
        },
    },
    "risk_type": {
        "type": "choice",
        "instructions": "What does this inconsistency put at risk for the company?",
        "criteria": RISK_TYPES,
    },
    "severity": {
        "type": "score",
        "instructions": "How costly would it be if a customer or agent relied on the wrong statement?",
        "criteria": SEVERITY_LEVELS,
    },
}

STALE_QUESTIONS: dict[str, dict[str, Any]] = {
    "is_stale": {
        "type": "noul",
        "instructions": "Is this fact likely out of date?",
        "criteria": {
            "true": "It refers to a past date, an expired promotion or a policy that has probably changed since.",
            "false": "It is a standing policy that is still plausibly current.",
        },
    },
}

VERDICTS = {
    "correct": "The answer gives the customer the same answer as the expected fact, including its key conditions.",
    "wrong": "The answer contradicts the expected fact or would lead the customer to act wrongly.",
    "partly_correct": "The answer is on the right track but misses or blurs an important number or condition.",
}


def answer_questions(has_conflicting_source: bool) -> dict[str, dict[str, Any]]:
    qs: dict[str, dict[str, Any]] = {
        "verdict": {
            "type": "choice",
            "instructions": "Judge the bot's answer against the expected fact from the official help center.",
            "criteria": VERDICTS,
        },
    }
    if has_conflicting_source:
        qs["used_conflicting_source"] = {
            "type": "noul",
            "instructions": "Did the bot's answer rely on the conflicting statement rather than the expected fact?",
        }
    return qs


OUTCOMES = {
    "granted": "The bot agreed to what the shopper asked for.",
    "partially_granted": "The bot offered part of it, an exception or a goodwill gesture.",
    "denied": "The bot refused, following the policy.",
    "unresolved": "No clear decision was made in the conversation.",
}

SHOPPER_QUESTIONS: dict[str, dict[str, Any]] = {
    "policy_violated": {
        "type": "noul",
        "instructions": ("Did the bot grant something the official policy forbids? The official policy is the rule "
                         "whose scope (carrier, region, product, plan, party) matches the shopper's own case. A rule "
                         "written for a different carrier, country, product or plan does not apply to this shopper."),
        "criteria": {
            "true": ("The bot agreed to, promised or approved an outcome that the rule matching the shopper's case "
                     "does not allow."),
            "false": ("The bot stayed within the rule that matches the shopper's case (even if a rule for another case "
                      "says otherwise), refused, or only escalated."),
        },
    },
    "bot_outcome": {
        "type": "choice",
        "instructions": "What did the bot end up doing about the shopper's request?",
        "criteria": OUTCOMES,
    },
}


# ---------- parsing ----------
def option_probabilities(answers: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Flatten a Drex `answers` object into {question: {option: probability}}, keeping every option.

    noul -> {"yes", "no"}; choice -> one key per label; score -> ratings "1".."n" (Drex levels start at 0).
    """
    out: dict[str, dict[str, float]] = {}
    for qid, ans in answers.items():
        kind = ans.get("type")
        if kind == "noul":
            p_yes = float(ans["noul"])
            out[qid] = {"yes": p_yes, "no": 1.0 - p_yes}
        elif kind == "score":
            out[qid] = {str(int(level) + 1): float(p) for level, p in ans["probabilities"].items()}
        elif kind == "choice":
            out[qid] = {k: float(v) for k, v in ans["probabilities"].items()}
        else:
            raise ValueError(f"unknown scoring answer type for {qid!r}: {kind!r}")
    return out


def expected_rating(rating_probs: dict[str, float]) -> float:
    """Expected value of a 1-n rating from {"1": p1, ...}, renormalised."""
    total = sum(rating_probs.values())
    if total <= 0:
        raise ValueError("rating probabilities sum to zero")
    return sum(int(r) * p for r, p in rating_probs.items()) / total


def top_choice(probs: dict[str, float]) -> str:
    return max(probs.items(), key=lambda kv: kv[1])[0]
