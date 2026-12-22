"""Claude calls. Every call returns schema-checked JSON and is logged (tokens, cache, cost, latency).

Haiku does high-volume fact extraction. Sonnet runs the simulated company bot, the shopper agent, question
writing, topic normalisation and fixes. Claude is never asked to judge: judging is Drex's job.
"""
from __future__ import annotations

import json
import time
from typing import Any

import anthropic

from .db import DB

# USD per token: (input, output, cache read). Cache writes cost 1.25x input (5-minute cache).
PRICES = {
    "claude-haiku-5-5": (0.10 / 1e6, 0.50 / 1e6, 0.01 / 1e6),
    "claude-sonnet-5-5": (2.00 / 1e6, 10.00 / 1e6, 0.10 / 1e6),
    "claude-sonnet-5": (2.00 / 1e6, 10.00 / 1e6, 0.20 / 1e6),
    "claude-opus-5-5": (4.00 / 1e6, 20.00 / 1e6, 0.20 / 1e6),
}
# Server-side fallback re-runs a request a safety classifier declined. Haiku 5.5 has none.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
NO_SERVER_FALLBACK = {"claude-haiku-5-5"}


class ClaudeError(RuntimeError):
    """One call failed; the pipeline skips that item and carries on."""


class ClaudeAccountError(RuntimeError):
    """The account cannot make calls (usage limit, credits, auth). Every later call would fail too: stop the job."""


ACCOUNT_HINTS = ("usage limit", "credit balance", "billing", "api key")


def is_account_error(e: Exception) -> bool:
    if isinstance(e, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return True
    return any(h in str(e).lower() for h in ACCOUNT_HINTS)


def cost_usd(model: str, inp: int, out: int, cache_read: int = 0, cache_write: int = 0) -> float:
    pin, pout, pread = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    return inp * pin + out * pout + cache_read * pread + cache_write * pin * 1.25


def cached_block(text: str) -> dict[str, Any]:
    """A system block marked for prompt caching (used for article text, which many calls share)."""
    return {"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}


class Claude:
    def __init__(self, db: DB, haiku: str = "claude-haiku-5-5", sonnet: str = "claude-sonnet-5-5",
                 client: Any | None = None):
        self.db = db
        self.haiku = haiku
        self.sonnet = sonnet
        self.client = client or anthropic.Anthropic()

    def json_call(self, purpose: str, model: str, system: list[dict] | str, messages: list[dict] | str,
                  schema: dict, *, effort: str = "low", max_tokens: int = 16000, audit_id: str | None = None,
                  step: str = "") -> dict:
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]
        req: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
            "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        }
        started = time.monotonic()
        try:
            if model in NO_SERVER_FALLBACK:
                resp = self.client.messages.create(**req)
            else:
                resp = self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **req)
        except anthropic.APIError as e:
            self.db.log_call("claude", purpose, model, _log_req(req), None, audit_id=audit_id, step=step,
                             latency_ms=(time.monotonic() - started) * 1000, error=str(e))
            if is_account_error(e):
                raise ClaudeAccountError(f"Language model account cannot make calls ({purpose}): {e}") from e
            raise ClaudeError(f"Language model {purpose} failed: {e}") from e

        u = resp.usage
        inp, out = u.input_tokens or 0, u.output_tokens or 0
        cread = getattr(u, "cache_read_input_tokens", 0) or 0
        cwrite = getattr(u, "cache_creation_input_tokens", 0) or 0
        text = next((b.text for b in reversed(resp.content) if getattr(b, "type", "") == "text"), "")
        bad = resp.stop_reason in ("refusal", "max_tokens")
        self.db.log_call(
            "claude", purpose, resp.model, _log_req(req), {"stop_reason": resp.stop_reason, "text": text},
            audit_id=audit_id, step=step, input_tokens=inp, output_tokens=out, cache_read_tokens=cread,
            cache_write_tokens=cwrite, cost_usd=cost_usd(resp.model, inp, out, cread, cwrite),
            latency_ms=(time.monotonic() - started) * 1000, error=resp.stop_reason if bad else None,
        )
        if resp.stop_reason == "refusal":
            raise ClaudeError(f"Language model declined the {purpose} request")
        if resp.stop_reason == "max_tokens":
            raise ClaudeError(f"Language model ran out of tokens on {purpose}")
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise ClaudeError(f"Language model returned invalid JSON for {purpose}") from e


def _log_req(req: dict) -> dict:
    """Log the full request, but keep the cached article corpus out of every row (it is in the articles table)."""
    sys = req["system"]
    if isinstance(sys, list):
        sys = [
            {"type": "text", "text": f"<{len(b['text'])} chars of cached article text>"} if b.get("cache_control") else b
            for b in sys
        ]
    return {k: v for k, v in req.items() if k != "system"} | {"system": sys}
