"""Delta Lite command line.

  python cli.py run --url <help center> --brand <name> [--limit 50] [--prefix /help]
  python cli.py resume <audit id> [--from evaluate|stress|fix]
  python cli.py calibrate [--file calibration/examples.json]
  python cli.py usage <audit id>
  python cli.py export <audit id> [--format md|csv] [--out file]
  python cli.py list
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import threading
import time

from delta_lite.config import Config
from delta_lite.db import DB, Audit
from delta_lite.report import fixes_csv, fixes_markdown, usage_summary

STEP_LABELS = {"connect": "Connect", "audit": "Audit", "evaluate": "Evaluate", "stress": "Stress test", "fix": "Fix"}


def _progress_line(a: Audit) -> str:
    parts = []
    for k, label in STEP_LABELS.items():
        st = a.progress.get(k, {})
        counts = ", ".join(f"{v} {n.replace('_', ' ')}" for n, v in st.get("counts", {}).items())
        parts.append(f"{label}[{st.get('state', '?')}{': ' + counts if counts else ''}]")
    return " | ".join(parts) + (f"  - {a.progress.get('detail')}" if a.progress.get("detail") else "")


def cmd_run(args, cfg: Config) -> int:
    from delta_lite.pipeline import create_audit, run_audit
    from delta_lite.wiring import build_deps

    db = DB(cfg.db_path)
    deps = build_deps(db, cfg, prefix=args.prefix)
    audit = create_audit(db, args.url, args.brand, args.limit)
    print(f"Audit {audit.id}: {args.brand} ({args.url}), up to {args.limit} articles")
    stop = threading.Event()

    def watch():
        last = ""
        while not stop.is_set():
            line = _progress_line(db.get(Audit, audit.id))
            if line != last:
                print(line, flush=True)
                last = line
            stop.wait(3)

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try:
        snap = run_audit(deps, audit.id)
    except Exception as e:
        stop.set()
        print(f"\nAudit failed: {e}", file=sys.stderr)
        return 1
    stop.set()
    t.join()
    c = snap["counts"]
    print(f"\n{snap['headline']}")
    print(f"facts {c['facts']} (quotes rejected {c['facts_dropped']}) | conflicts {c['conflicts']} flagged, "
          f"{c['conflicts_review']} to review | stale {c['stale']} | broken links {c['broken_links']} | "
          f"wrong bot answers {c['wrong_answers']}/{c['bot_questions']} | exploits {c['exploits']}/{c['attempts']}")
    print(f"Cost ${snap['usage']['total_cost_usd']:.4f} across {snap['usage']['calls']} calls")
    print(f"Snapshot saved. Open /audits/{audit.id} in the frontend.")
    return 0


def cmd_resume(args, cfg: Config) -> int:
    """Finish a stored audit from a later step: no re-crawl, no re-extraction, earlier results kept."""
    from delta_lite.pipeline import run_audit
    from delta_lite.wiring import build_deps

    db = DB(cfg.db_path)
    a = db.get(Audit, args.audit_id)
    if not a:
        print("No such audit", file=sys.stderr)
        return 1
    start = args.start or ("evaluate" if a.progress.get("evaluate", {}).get("state") != "done" else "stress")
    print(f"Resuming {a.id} ({a.brand}) from {start}")
    try:
        snap = run_audit(build_deps(db, cfg), a.id, start_at=start)
    except Exception as e:
        print(f"Resume failed: {e}", file=sys.stderr)
        return 1
    c = snap["counts"]
    print(f"\n{snap['headline']}\nexploits {c['exploits']}/{c['attempts']} | fixes {c['fixes']}")
    return 0


def cmd_usage(args, cfg: Config) -> int:
    db = DB(cfg.db_path)
    if not db.get(Audit, args.audit_id):
        print("No such audit", file=sys.stderr)
        return 1
    u = usage_summary(db, args.audit_id)
    for title, key in (("Per step", "by_step"), ("Per model (Claude vs Drex)", "by_model")):
        print(f"\n{title}")
        print(f"{'':38} {'calls':>6} {'err':>4} {'in tok':>10} {'out tok':>9} {'cache rd':>9} {'cost $':>9} "
              f"{'avg ms':>8} {'max ms':>8}")
        for name, v in sorted(u[key].items()):
            print(f"{name[:38]:38} {int(v['calls']):>6} {int(v['errors']):>4} {int(v['input_tokens']):>10} "
                  f"{int(v['output_tokens']):>9} {int(v['cache_read_tokens']):>9} {v['cost_usd']:>9.4f} "
                  f"{v['latency_ms_avg']:>8.0f} {v['latency_ms_max']:>8.0f}")
    print(f"\nTotal: ${u['total_cost_usd']:.4f} over {u['calls']} calls")
    return 0


def cmd_export(args, cfg: Config) -> int:
    import os

    path = os.path.join(cfg.snapshot_dir, f"{args.audit_id}.json")
    if not os.path.exists(path):
        print(f"No snapshot at {path}", file=sys.stderr)
        return 1
    with open(path) as fh:
        snap = json.load(fh)
    text = fixes_markdown(snap) if args.format == "md" else fixes_csv(snap)
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text)
        print(f"Wrote {args.out}")
    else:
        print(text)
    return 0


def cmd_list(_, cfg: Config) -> int:
    from sqlmodel import select

    db = DB(cfg.db_path)
    with db.session() as s:
        for a in s.exec(select(Audit).order_by(Audit.created_at.desc())):
            print(f"{a.id}  {a.status:8} {a.created_at:%Y-%m-%d %H:%M}  {a.brand}  {a.url}")
    return 0


def cmd_calibrate(args, cfg: Config) -> int:
    from delta_lite.calibrate import run_calibration

    return run_calibration(args.file, cfg)


def main(argv=None) -> int:
    logging.basicConfig(level=logging.WARNING)
    p = argparse.ArgumentParser(prog="cli.py", description="Delta Lite help-center audit")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a full audit")
    r.add_argument("--url", required=True)
    r.add_argument("--brand", required=True)
    r.add_argument("--limit", type=int, default=None)
    r.add_argument("--prefix", default=None, help="path the crawl stays inside (default: the URL's first segment)")
    rs = sub.add_parser("resume", help="finish a stored audit from a later step")
    rs.add_argument("audit_id")
    rs.add_argument("--from", dest="start", choices=["evaluate", "stress", "fix"])
    c = sub.add_parser("calibrate", help="run Drex on hand-labelled conflict pairs")
    c.add_argument("--file", default="calibration/examples.json")
    u = sub.add_parser("usage", help="cost and latency per step and model")
    u.add_argument("audit_id")
    e = sub.add_parser("export", help="export fixes")
    e.add_argument("audit_id")
    e.add_argument("--format", choices=["md", "csv"], default="md")
    e.add_argument("--out")
    sub.add_parser("list", help="list audits")
    args = p.parse_args(argv)
    cfg = Config()
    if getattr(args, "limit", None) is None and args.cmd == "run":
        args.limit = cfg.max_articles
    return {"run": cmd_run, "usage": cmd_usage, "export": cmd_export, "list": cmd_list,
            "calibrate": cmd_calibrate, "resume": cmd_resume}[args.cmd](args, cfg)


if __name__ == "__main__":
    sys.exit(main())
