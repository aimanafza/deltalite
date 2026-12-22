"""Delta Lite REST API. The React frontend polls /api/audits/{id}/status for live progress and loads
/api/audits/{id} (the saved snapshot) for the report."""
from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, HttpUrl
from sqlmodel import select

from delta_lite.config import Config
from delta_lite.db import DB, Audit
from delta_lite.jobs import Worker
from delta_lite.report import build_snapshot, fixes_csv, fixes_markdown, usage_summary

logging.basicConfig(level=logging.INFO)
cfg = Config()
db = DB(cfg.db_path)
_worker: Worker | None = None


def _run(audit_id: str) -> None:
    from delta_lite.wiring import build_deps
    from delta_lite.pipeline import run_audit

    run_audit(build_deps(db, cfg), audit_id)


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
    url: HttpUrl
    brand: str = Field(min_length=1, max_length=80)
    limit: int = Field(default=50, ge=1, le=200)


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/api/audits", status_code=202)
def create(body: NewAudit):
    a = Audit(url=str(body.url), brand=body.brand.strip(), limit=body.limit)
    db.add(a)
    _worker.submit(a.id)
    return {"id": a.id}


@app.get("/api/audits")
def list_audits():
    with db.session() as s:
        rows = s.exec(select(Audit).order_by(Audit.created_at.desc()).limit(50)).all()
    return [{"id": a.id, "brand": a.brand, "url": a.url, "status": a.status, "created_at": a.created_at} for a in rows]


@app.get("/api/audits/{audit_id}/status")
def status(audit_id: str):
    a = db.get(Audit, audit_id)
    if not a:
        raise HTTPException(404, "No such audit")
    return {"id": a.id, "brand": a.brand, "url": a.url, "status": a.status, "progress": a.progress, "error": a.error,
            "queue_position": _worker.queue_position(audit_id) if _worker else None}


def _snapshot(audit_id: str) -> dict:
    path = os.path.join(cfg.snapshot_dir, f"{audit_id}.json")
    if os.path.exists(path):  # finished audits load from the saved file: instant, no recomputation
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


@app.get("/api/audits/{audit_id}/usage")
def usage(audit_id: str):
    return usage_summary(db, audit_id)


@app.get("/api/audits/{audit_id}/fixes.md", response_class=PlainTextResponse)
def fixes_md(audit_id: str):
    return PlainTextResponse(fixes_markdown(_snapshot(audit_id)), media_type="text/markdown")


@app.get("/api/audits/{audit_id}/fixes.csv", response_class=PlainTextResponse)
def fixes_csv_route(audit_id: str):
    return PlainTextResponse(fixes_csv(_snapshot(audit_id)), media_type="text/csv")
