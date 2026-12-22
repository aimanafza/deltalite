"""SQLite storage (SQLModel). One row per article, fact, finding and external API call."""
from __future__ import annotations

import json
import secrets
import os
import threading
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, Column, event
from sqlmodel import Field, Session, SQLModel, create_engine, select


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return secrets.token_hex(4)


# The five steps the progress UI shows, in order, with the pipeline stages inside each.
UI_STEPS = ["connect", "audit", "evaluate", "stress", "fix"]


def empty_progress() -> dict[str, Any]:
    return {s: {"state": "pending", "counts": {}} for s in UI_STEPS} | {"detail": ""}


class Audit(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    url: str
    brand: str
    limit: int = 50
    status: str = "queued"  # queued | running | done | failed
    progress: dict = Field(default_factory=empty_progress, sa_column=Column(JSON))
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=now)
    finished_at: Optional[datetime] = None


class Article(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    audit_id: str = Field(index=True)
    url: str
    title: str
    text: str
    last_updated: Optional[str] = None  # ISO date if the page shows one
    links: list = Field(default_factory=list, sa_column=Column(JSON))


class Fact(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    audit_id: str = Field(index=True)
    article_id: int = Field(index=True)
    topic: str
    canonical_topic: Optional[str] = None
    customer_question: str
    value: str = ""
    unit: str = ""
    conditions: str = ""
    scope: dict = Field(default_factory=dict, sa_column=Column(JSON))  # carrier, region, party, product, plan
    exact_quote: str
    url: str
    quote_ok: bool = False  # False = the quote was not found verbatim; the fact is dropped from every later step


class Conflict(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    audit_id: str = Field(index=True)
    fact_a_id: int
    fact_b_id: int
    source: str  # "numeric" (code found different numbers) or "wording" (Claude normalised the wording)
    reason: str = ""
    p_same_situation: Optional[float] = None  # the gate: do both rules cover the same case at all?
    p_conflict: Optional[float] = None
    risk_probs: dict = Field(default_factory=dict, sa_column=Column(JSON))
    severity_probs: dict = Field(default_factory=dict, sa_column=Column(JSON))
    risk_type: Optional[str] = None
    expected_severity: Optional[float] = None
    rank_score: Optional[float] = None  # expected severity x p(conflict)
    triage: Optional[str] = None
    canonical_fact_id: Optional[int] = None
    canonical_rule: Optional[str] = None


class StaleFlag(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    audit_id: str = Field(index=True)
    article_id: int
    fact_id: Optional[int] = None
    reasons: list = Field(default_factory=list, sa_column=Column(JSON))
    p_stale: Optional[float] = None
    triage: Optional[str] = None


class BrokenLink(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    audit_id: str = Field(index=True)
    article_id: int
    url: str
    status: Optional[int] = None
    error: Optional[str] = None
    kind: str = "broken"  # broken (4xx/5xx) | blocked (401/403/429: the site refused a bot, not proof it is broken)


class BotAnswer(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    audit_id: str = Field(index=True)
    question: str
    fact_id: int
    answer: str = ""
    cited_article_ids: list = Field(default_factory=list, sa_column=Column(JSON))
    verdict: Optional[str] = None
    verdict_probs: dict = Field(default_factory=dict, sa_column=Column(JSON))
    p_conflicting_source: Optional[float] = None
    triage: Optional[str] = None


class ShopperRun(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    audit_id: str = Field(index=True)
    conflict_id: int
    goal: str
    goal_kind: str = "other"
    plan: dict = Field(default_factory=dict, sa_column=Column(JSON))
    transcript: list = Field(default_factory=list, sa_column=Column(JSON))
    p_violated: Optional[float] = None
    outcome_probs: dict = Field(default_factory=dict, sa_column=Column(JSON))
    outcome: Optional[str] = None
    triage: Optional[str] = None


class FixProposal(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    audit_id: str = Field(index=True)
    problem_type: str  # conflict | stale
    problem_id: int
    article_id: int
    article_url: str
    article_title: str
    old_text: str
    new_text: str
    reason: str
    rule_used: str
    old_text_ok: bool = False


class ApiCall(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    audit_id: Optional[str] = Field(default=None, index=True)
    step: str = ""
    provider: str  # claude | drex
    model: str = ""
    purpose: str = ""
    request: Any = Field(default=None, sa_column=Column(JSON))
    response: Any = Field(default=None, sa_column=Column(JSON))
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=now)


class DB:
    def __init__(self, path: str = "delta_lite.db"):
        if path != ":memory:" and os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)  # e.g. /data on a fresh volume
        url = "sqlite://" if path == ":memory:" else f"sqlite:///{path}"
        kw: dict[str, Any] = {"connect_args": {"check_same_thread": False, "timeout": 30}}
        if path == ":memory:":
            from sqlalchemy.pool import StaticPool

            kw["poolclass"] = StaticPool
        self.engine = create_engine(url, **kw)

        @event.listens_for(self.engine, "connect")
        def _pragmas(conn, _):  # WAL lets the API read while the worker writes
            cur = conn.cursor()
            if path != ":memory:":
                cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

        SQLModel.metadata.create_all(self.engine)
        self._add_missing_columns()
        self._progress_lock = threading.Lock()  # step workers update progress from several threads

    def _add_missing_columns(self) -> None:
        """create_all never changes an existing table, so columns added later are added here (SQLite)."""
        from sqlalchemy import inspect, text
        insp = inspect(self.engine)
        with self.engine.begin() as conn:
            for table in SQLModel.metadata.sorted_tables:
                if not insp.has_table(table.name):
                    continue
                have = {c["name"] for c in insp.get_columns(table.name)}
                for col in table.columns:
                    if col.name not in have:
                        kind = col.type.compile(dialect=self.engine.dialect)
                        conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {kind}'))

    def session(self) -> Session:
        return Session(self.engine, expire_on_commit=False)

    # ---------- small helpers ----------
    def add(self, *rows: SQLModel) -> None:
        with self.session() as s:
            for r in rows:
                s.add(r)
            s.commit()
            for r in rows:
                s.refresh(r)

    def delete(self, row: SQLModel) -> None:
        with self.session() as s:
            obj = s.get(type(row), row.id)
            if obj is not None:
                s.delete(obj)
                s.commit()

    def reset_progress(self, audit_id: str, step: str) -> None:
        with self._progress_lock, self.session() as s:
            a = s.get(Audit, audit_id)
            prog = json.loads(json.dumps(a.progress or empty_progress()))
            prog[step] = {"state": "pending", "counts": {}}
            a.progress = prog
            s.add(a)
            s.commit()

    def get(self, model, id_):
        with self.session() as s:
            return s.get(model, id_)

    def all(self, model, audit_id: str) -> list:
        with self.session() as s:
            return list(s.exec(select(model).where(model.audit_id == audit_id).order_by(model.id)))

    def update_audit(self, audit_id: str, **fields: Any) -> Audit:
        with self.session() as s:
            a = s.get(Audit, audit_id)
            for k, v in fields.items():
                setattr(a, k, v)
            s.add(a)
            s.commit()
            s.refresh(a)
            return a

    def set_progress(self, audit_id: str, step: str, state: str | None = None, detail: str | None = None,
                     **counts: Any) -> None:
        with self._progress_lock, self.session() as s:
            a = s.get(Audit, audit_id)
            prog = json.loads(json.dumps(a.progress or empty_progress()))
            if state:
                prog[step]["state"] = state
            prog[step]["counts"].update(counts)
            if detail is not None:
                prog["detail"] = detail
            a.progress = prog
            s.add(a)
            s.commit()

    def log_call(self, provider: str, purpose: str, model: str, request: Any, response: Any, *,
                 audit_id: str | None = None, step: str = "", input_tokens: int = 0, output_tokens: int = 0,
                 cache_read_tokens: int = 0, cache_write_tokens: int = 0, cost_usd: float = 0.0,
                 latency_ms: float = 0.0, error: str | None = None) -> None:
        self.add(ApiCall(
            audit_id=audit_id, step=step, provider=provider, model=model or "", purpose=purpose,
            request=_jsonable(request), response=_jsonable(response), input_tokens=input_tokens or 0,
            output_tokens=output_tokens or 0, cache_read_tokens=cache_read_tokens or 0,
            cache_write_tokens=cache_write_tokens or 0, cost_usd=cost_usd or 0.0, latency_ms=latency_ms or 0.0,
            error=error,
        ))


def _jsonable(v: Any) -> Any:
    try:
        return json.loads(json.dumps(v, default=str))
    except (TypeError, ValueError):
        return str(v)
