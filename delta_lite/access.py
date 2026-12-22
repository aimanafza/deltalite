"""Who may start an audit: single-use access codes, and a hard cap on paid runs.

Codes come from ACCESS_CODES (comma separated) and are never stored: the database keeps only a SHA-256
of each code it has seen used. A run that failed before any model call (for example the site blocked
the crawler) gives its code back, since it cost nothing.
"""
from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections import defaultdict, deque

from sqlmodel import Field, SQLModel, select

from .db import DB, ApiCall, now

MAX_BAD_TRIES = 8  # per client, per hour: codes are long, this just stops scripted guessing
_WINDOW = 3600.0


class CodeUse(SQLModel, table=True):
    code_hash: str = Field(primary_key=True)
    audit_id: str = Field(index=True)
    used_at: str = Field(default_factory=lambda: now().isoformat())


def _hash(code: str) -> str:
    return hashlib.sha256(code.strip().encode()).hexdigest()


def parse_codes(raw: str) -> list[str]:
    return [c.strip() for c in (raw or "").split(",") if c.strip()]


class AccessError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class Gate:
    def __init__(self, db: DB, codes: list[str], max_runs: int, clock=time.monotonic):
        self.db = db
        self.codes = codes
        self.max_runs = max_runs
        self._lock = threading.Lock()
        self._bad: dict[str, deque[float]] = defaultdict(deque)
        self._clock = clock
        SQLModel.metadata.create_all(db.engine, tables=[CodeUse.__table__])

    def used(self) -> int:
        with self.db.session() as s:
            return len(s.exec(select(CodeUse)).all())

    def runs_left(self) -> int:
        return max(0, min(self.max_runs, len(self.codes)) - self.used())

    def _too_many(self, client: str) -> bool:
        q, t = self._bad[client], self._clock()
        while q and t - q[0] > _WINDOW:
            q.popleft()
        return len(q) >= MAX_BAD_TRIES

    def consume(self, code: str, audit_id: str, client: str = "?") -> None:
        """Marks the code used for this audit, or raises AccessError. Checked and written under one lock."""
        with self._lock:
            if self._too_many(client):
                raise AccessError(429, "Too many wrong codes. Try again in an hour.")
            given = (code or "").strip()
            known = any(hmac.compare_digest(given.encode(), c.encode()) for c in self.codes) if given else False
            if not known:
                self._bad[client].append(self._clock())
                raise AccessError(403, "That access code is not valid.")
            h = _hash(given)
            with self.db.session() as s:
                if s.get(CodeUse, h):
                    raise AccessError(403, "That access code has already been used.")
                if len(s.exec(select(CodeUse)).all()) >= self.max_runs:
                    raise AccessError(403, "No audit runs are left on this demo.")
                s.add(CodeUse(code_hash=h, audit_id=audit_id))
                s.commit()

    def release_if_free(self, audit_id: str) -> bool:
        """Gives the code back when the audit made no model calls. Returns True if it did."""
        with self._lock, self.db.session() as s:
            if s.exec(select(ApiCall).where(ApiCall.audit_id == audit_id)).first():
                return False
            use = s.exec(select(CodeUse).where(CodeUse.audit_id == audit_id)).first()
            if not use:
                return False
            s.delete(use)
            s.commit()
            return True
