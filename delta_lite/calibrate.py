"""`python cli.py calibrate`: run the conflict questions on hand-labelled pairs and print agreement, so question
wording can be tuned before full runs."""
from __future__ import annotations

import json

from .config import Config
from .conflicts import judge_conflict
from .db import DB
from .scorer import DrexClient
from .triage import triage


def state_for(ex: dict) -> dict:
    side = lambda s: {"quote": s["quote"], "conditions": s.get("conditions", ""), "url": s.get("url", ""),  # noqa: E731
                      "page_title": s.get("title", ""), "page_last_updated": s.get("last_updated")}
    return {"customer_question": ex["customer_question"], "statement_a": side(ex["a"]), "statement_b": side(ex["b"])}


def run_calibration(path: str, cfg: Config, drex=None, out=print) -> int:
    with open(path) as fh:
        examples = json.load(fh)["examples"]
    drex = drex or DrexClient(cfg.drex_api_key, DB(cfg.db_path), base_url=cfg.drex_base_url, model=cfg.drex_model)
    agree = {"is_conflict": [0, 0], "risk_type": [0, 0], "severity": [0, 0]}
    for ex in examples:
        j = judge_conflict(drex, state_for(ex), audit_id=None)
        lab = ex.get("labels") or {}
        pred = j["p_conflict"] > 0.5
        sev = round(j["expected_severity"])
        risk = " ".join(f"{k} {v:.2f}" for k, v in sorted(j["risk_probs"].items(), key=lambda kv: -kv[1]))
        sevp = " ".join(f"{k}:{v:.2f}" for k, v in sorted(j["severity_probs"].items()))
        marks = []
        if lab.get("is_conflict") is not None:
            ok = pred == lab["is_conflict"]
            agree["is_conflict"][0] += ok
            agree["is_conflict"][1] += 1
            marks.append(f"is_conflict {'OK' if ok else 'MISS'} (label {lab['is_conflict']})")
        if lab.get("risk_type"):
            ok = j["risk_type"] == lab["risk_type"]
            agree["risk_type"][0] += ok
            agree["risk_type"][1] += 1
            marks.append(f"risk {'OK' if ok else 'MISS'} (label {lab['risk_type']})")
        if lab.get("severity"):
            ok = abs(sev - int(lab["severity"])) <= 1
            agree["severity"][0] += ok
            agree["severity"][1] += 1
            marks.append(f"severity {'OK' if ok else 'MISS'} within 1 (label {lab['severity']})")
        out(f"\n[{ex['id']}] {ex['customer_question']}")
        out(f"  p(conflict)={j['p_conflict']:.3f} -> {triage(j['p_conflict'], cfg.flag_threshold, cfg.review_threshold)}")
        out(f"  risk: {risk}")
        out(f"  severity E={j['expected_severity']:.2f}  [{sevp}]")
        out("  " + ("; ".join(marks) if marks else "no labels yet"))
    out("\nAgreement")
    for k, (ok, n) in agree.items():
        out(f"  {k:12} {ok}/{n}" + (f" ({ok / n:.0%})" if n else " (no labels)"))
    return 0
