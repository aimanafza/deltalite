"""Background jobs: one worker thread runs audits one at a time, in order."""
from __future__ import annotations

import logging
import queue
import threading
from typing import Callable

from .db import DB, Audit, now

log = logging.getLogger("delta_lite")


class Worker:
    def __init__(self, db: DB, run: Callable[[str], object]):
        self.db = db
        self.run = run
        self.q: queue.Queue[str] = queue.Queue()
        self.thread = threading.Thread(target=self._loop, name="audit-worker", daemon=True)

    def start(self) -> None:
        # An audit left "running" by a restart can't resume mid-step; mark it failed so the UI says so.
        from sqlmodel import select

        with self.db.session() as s:
            for a in s.exec(select(Audit).where(Audit.status.in_(["running", "queued"]))):
                if a.status == "running":
                    a.status, a.error, a.finished_at = "failed", "Interrupted by a server restart", now()
                    s.add(a)
                else:
                    self.q.put(a.id)
            s.commit()
        self.thread.start()

    def submit(self, audit_id: str) -> None:
        self.q.put(audit_id)

    def queue_position(self, audit_id: str) -> int | None:
        items = list(self.q.queue)
        return items.index(audit_id) + 1 if audit_id in items else None

    def _loop(self) -> None:
        while True:
            audit_id = self.q.get()
            try:
                self.run(audit_id)
            except Exception:  # run_audit already stored the error on the audit
                log.exception("job %s failed", audit_id)
            finally:
                self.q.task_done()
