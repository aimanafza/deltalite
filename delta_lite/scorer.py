"""Client for the hosted scoring model: POST /v1/systemone, typed questions, retries, cost log.

Schema per https://console.nace.ai/docs/drex/api-reference/systemone (read 2026-12-22):
  request:  {"model", "state", "questions": {id: {"type", "instructions", "criteria"}}}
            noul   -> criteria optional {"true": ..., "false": ...}
            choice -> criteria {label: description, ...}   (at least one label)
            score  -> criteria [level0, level1, ...]       (ascending, index is the score)
  auth:     Authorization: Bearer nace_sk_...
  response: {"model", "answers": {id: {...}}, "usage": {"input_tokens", "output_tokens"},
             "evaluation_time_ms", "request_id"}
            noul   -> {"type": "noul", "noul": p_yes, "confidence"}
            choice -> {"type": "choice", "choice": label, "confidence", "probabilities": {label: p}}
            score  -> {"type": "score", "score": expected_index, "probabilities": {"0": p, ...}, "legend", "confidence"}
  retries:  429 / 503 / 529 carry retry-after-ms; 500 is retried once.
Billing: input tokens only, $0.04 per 1M on drex-max-v2 (as in PACK Scout). Only a 200 is billed.
"""
from __future__ import annotations

import time
from typing import Any

import httpx

from .db import DB

DREX_USD_PER_INPUT_TOKEN = 0.04 / 1_000_000
RETRYABLE = {429, 500, 502, 503, 504, 529}


class DrexError(RuntimeError):
    pass


class DrexClient:
    def __init__(self, api_key: str, db: DB, base_url: str = "https://console.nace.ai",
                 model: str = "drex-max-v2", http: httpx.Client | None = None, max_retries: int = 3,
                 sleep=time.sleep):
        if not api_key:
            raise DrexError("JUDGE_API_KEY is not set")
        self.db = db
        self.model = model
        self.url = f"{base_url.rstrip('/')}/v1/systemone"
        self.http = http or httpx.Client(timeout=120)
        self.headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        self.max_retries = max_retries
        self.sleep = sleep

    def system_one(self, state: Any, questions: dict[str, Any], *, audit_id: str | None = None,
                   step: str = "", purpose: str = "judge") -> dict[str, Any]:
        body = {"model": self.model, "state": state, "questions": questions}
        attempt = 0
        started = time.monotonic()
        while True:
            try:
                resp = self.http.post(self.url, json=body, headers=self.headers)
            except httpx.TransportError as e:
                if attempt < self.max_retries:
                    attempt += 1
                    self.sleep(min(2**attempt, 30))
                    continue
                ms = (time.monotonic() - started) * 1000
                self.db.log_call("drex", purpose, self.model, body, None, audit_id=audit_id, step=step,
                                 latency_ms=ms, error=f"transport: {e}")
                raise DrexError(f"Scoring model unreachable: {e}") from e
            # 500 is retried once (per the docs); the capacity codes up to max_retries.
            limit = 1 if resp.status_code == 500 else self.max_retries
            if resp.status_code in RETRYABLE and attempt < limit:
                attempt += 1
                wait = resp.headers.get("retry-after-ms")
                delay = float(wait) / 1000 if wait else float(resp.headers.get("retry-after") or 2**attempt)
                self.sleep(min(delay, 30))
                continue
            break

        data = _json(resp)
        ms = (time.monotonic() - started) * 1000  # round trip including retries
        if resp.status_code != 200:
            err = (data or {}).get("error", {}) if isinstance(data, dict) else {}
            msg = f"Scoring model {resp.status_code} {err.get('type', '')}: {err.get('message', resp.text[:300])}"
            self.db.log_call("drex", purpose, self.model, body, data, audit_id=audit_id, step=step,
                             latency_ms=ms, error=msg)
            raise DrexError(msg)

        usage = data.get("usage") or {}
        in_tok = usage.get("input_tokens") or 0
        self.db.log_call(
            "drex", purpose, data.get("model", self.model), body,
            data | {"client_round_trip_ms": round(ms, 1)}, audit_id=audit_id, step=step,
            input_tokens=in_tok, output_tokens=usage.get("output_tokens") or 0,
            cost_usd=in_tok * DREX_USD_PER_INPUT_TOKEN,
            # evaluation_time_ms is Drex's own number; fall back to our round trip if it is missing
            latency_ms=float(data.get("evaluation_time_ms") or ms),
        )
        return data


def _json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return {"raw": resp.text[:2000]}
