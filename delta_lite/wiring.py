"""Build the real dependencies (Claude, Drex, crawler) from config. Tests build fakes instead."""
from __future__ import annotations

import os

from .config import ROOT, Config
from .crawl import Fetcher
from .db import DB
from .scorer import DrexClient
from .llm import Claude
from .pipeline import Deps


def build_deps(db: DB, cfg: Config, **overrides) -> Deps:
    claude = Claude(db, haiku=cfg.haiku_model, sonnet=cfg.sonnet_model)
    drex = DrexClient(cfg.drex_api_key, db, base_url=cfg.drex_base_url, model=cfg.drex_model)
    fetcher = Fetcher(cfg.user_agent, cfg.requests_per_second)
    web_snapshots = os.path.join(ROOT, "web", "public", "snapshots")  # bundled copy so demos load offline
    return Deps(db=db, cfg=cfg, claude=claude, drex=drex, fetcher=fetcher,
                snapshot_dirs=(cfg.snapshot_dir, web_snapshots), **overrides)
