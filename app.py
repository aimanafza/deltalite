"""Delta Lite REST API. The React frontend polls /api/audits/{id}/status for live progress and loads
/api/audits/{id} (the saved snapshot) for the report."""
from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, HttpUrl
from sqlmodel import select

from delta_lite.access import AccessError, Gate, parse_codes
from delta_lite.config import ROOT, Config
from delta_lite.db import DB, Audit
from delta_lite.jobs import Worker
from delta_lite.presets import PUBLISHED, SUPERSEDED, PRESETS, preset, preset_for_url
from delta_lite.report import build_snapshot, fixes_csv, fixes_markdown

logging.basicConfig(level=logging.INFO)
cfg = Config()
db = DB(cfg.db_path)
gate = Gate(db, parse_codes(cfg.access_codes), cfg.max_runs)
_worker: Worker | None = None
log = logging.getLogger("delta_lite")


def _run(audit_id: str) -> None:
    from delta_lite.wiring import build_deps
    from delta_lite.pipeline import run_audit

    a = db.get(Audit, audit_id)
    site = preset_for_url(a.url) if a else None
    try:
        run_audit(build_deps(db, cfg, prefix=site.get("prefix") if site else None), audit_id)
    except Exception:
        if gate.release_if_free(audit_id):  # failed before spending anything: the code works again
            log.info("audit %s failed before any model call; its access code was released", audit_id)
        raise


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _worker
    _worker = Worker(db, _run)
    _worker.start()
    yield


app = FastAPI(title="Delta Lite", lifespan=lifespan)
def cors_origins(raw: str) -> list[str]:
    """Browsers send "https://site.app" with no slash or path, so normalise what was typed in the settings."""
    return [o.strip().strip("'\"").rstrip("/") for o in raw.split(",") if o.strip().strip("'\"")]


app.add_middleware(CORSMiddleware, allow_origins=cors_origins(cfg.cors_origins),
                   allow_methods=["GET", "POST"], allow_headers=["*"])


class NewAudit(BaseModel):
    site: str = Field(min_length=1, max_length=40)  # a preset id: only checked help centers can be run
    code: str = Field(min_length=1, max_length=64)


def _on_volume(path: str) -> bool:
    """True when path sits on a mounted disk other than the container's own (which a redeploy replaces)."""
    try:
        d = os.path.dirname(os.path.abspath(path)) or "."
        while not os.path.ismount(d):
            d = os.path.dirname(d)
        return d != "/"
    except OSError:
        return False


@app.get("/health")
def health():
    # Paths only, no secrets: lets us confirm the database survives redeploys.
    return {"ok": True, "db_path": cfg.db_path, "db_on_volume": _on_volume(cfg.db_path),
            "snapshot_dir": cfg.snapshot_dir, "snapshots_on_volume": _on_volume(cfg.snapshot_dir)}


def _taken_urls() -> set[str]:
    """Sites that already have a finished or running audit: they come off the menu."""
    with db.session() as s:
        rows = s.exec(select(Audit).where(Audit.status.in_(["queued", "running", "done"]))).all()
    return {a.url for a in rows}


@app.get("/api/access")
def access():
    """What the start page needs: the sites on offer and how many paid runs are left. Never the codes."""
    return {"runs_left": gate.runs_left(), "runs_used": gate.used(), "max_runs": cfg.max_runs,
            "sites": [{k: p[k] for k in ("id", "brand", "url", "blurb")} for p in PRESETS
                      if p["url"] not in _taken_urls()]}


@app.post("/api/audits", status_code=202)
def create(body: NewAudit, request: Request):
    site = preset(body.site)
    if not site:
        raise HTTPException(400, "Pick one of the listed help centers.")
    if site["url"] in _taken_urls():
        raise HTTPException(409, "That help center already has a report. Pick another one.")
    a = Audit(url=site["url"], brand=site["brand"], limit=site.get("limit", 50))
    client = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0]
    try:
        gate.consume(body.code, a.id, client)
    except AccessError as e:
        raise HTTPException(e.status, e.message)
    db.add(a)
    _worker.submit(a.id)
    return {"id": a.id}


@app.get("/api/audits")
def list_audits():
    with db.session() as s:
        rows = s.exec(select(Audit).order_by(Audit.created_at.desc()).limit(50)).all()
    out = [{"id": a.id, "brand": a.brand, "url": a.url, "status": a.status, "created_at": a.created_at}
           for a in rows if a.id not in SUPERSEDED]
    have = {a["id"] for a in out}
    out += [{**p, "status": "done"} for p in PUBLISHED if p["id"] not in have]
    return out


@app.get("/api/audits/{audit_id}/status")
def status(audit_id: str):
    a = db.get(Audit, audit_id)
    if not a:
        raise HTTPException(404, "No such audit")
    return {"id": a.id, "brand": a.brand, "url": a.url, "status": a.status, "progress": a.progress, "error": a.error,
            "queue_position": _worker.queue_position(audit_id) if _worker else None}


def _snapshot(audit_id: str) -> dict:
    audit_id = SUPERSEDED.get(audit_id, audit_id)  # an old run that was redone opens the new report
    # Finished audits load from the saved file: the volume first, then the ones shipped in the repo.
    for d in (cfg.snapshot_dir, os.path.join(ROOT, "snapshots")):
        path = os.path.join(d, f"{audit_id}.json")
        if os.path.exists(path):
            with open(path) as fh:
                return json.load(fh)
    a = db.get(Audit, audit_id)
    if not a:
        raise HTTPException(404, "No such audit")
    if a.status != "done":
        raise HTTPException(409, f"Audit is {a.status}")
    return build_snapshot(db, audit_id, cfg.flag_threshold, cfg.review_threshold)


@app.get("/api/audits/{audit_id}")
def report(audit_id: str):
    return _snapshot(audit_id)


@app.get("/api/audits/{audit_id}/fixes.md", response_class=PlainTextResponse)
def fixes_md(audit_id: str):
    return PlainTextResponse(fixes_markdown(_snapshot(audit_id)), media_type="text/markdown")


@app.get("/api/audits/{audit_id}/fixes.csv", response_class=PlainTextResponse)
def fixes_csv_route(audit_id: str):
    return PlainTextResponse(fixes_csv(_snapshot(audit_id)), media_type="text/csv")
