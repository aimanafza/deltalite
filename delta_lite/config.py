"""All tunable settings in one place. Values come from the environment (.env), with safe defaults."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))


def _env(*names: str, default: str = "") -> str:
    """First set variable among names: the neutral name first, the older provider-specific names after."""
    return next((os.environ[n] for n in names if os.environ.get(n)), default)


# The language-model SDK reads its key from the environment itself, so copy the neutral name across.
if os.environ.get("LLM_API_KEY") and not os.environ.get("ANTHROPIC_API_KEY"):
    os.environ["ANTHROPIC_API_KEY"] = os.environ["LLM_API_KEY"]


def _path(name: str, default: str) -> str:
    """Relative paths are taken from the project folder, not from wherever the server was started."""
    v = os.getenv(name, default)
    return v if v == ":memory:" or os.path.isabs(v) else os.path.join(ROOT, v)


def _f(name: str, default: float) -> float:
    return float(os.getenv(name, default))


def _i(name: str, default: int) -> int:
    return int(os.getenv(name, default))


@dataclass
class Config:
    anthropic_api_key: str = field(default_factory=lambda: _env("LLM_API_KEY", "ANTHROPIC_API_KEY"))
    haiku_model: str = field(default_factory=lambda: _env("EXTRACT_MODEL", "HAIKU_MODEL", default="claude-haiku-5-5"))
    sonnet_model: str = field(default_factory=lambda: _env("WRITER_MODEL", "SONNET_MODEL", default="claude-sonnet-5-5"))

    drex_api_key: str = field(default_factory=lambda: _env("JUDGE_API_KEY", "DREX_API_KEY", "NACE_API_KEY"))
    drex_model: str = field(default_factory=lambda: _env("JUDGE_MODEL", "DREX_MODEL", default="drex-max-v2"))
    drex_base_url: str = field(default_factory=lambda: _env("JUDGE_BASE_URL", "DREX_BASE_URL", default="https://console.nace.ai"))

    max_articles: int = field(default_factory=lambda: _i("MAX_ARTICLES", 50))
    bot_questions: int = field(default_factory=lambda: _i("BOT_QUESTIONS", 20))
    max_shopper_scenarios: int = field(default_factory=lambda: _i("MAX_SHOPPER_SCENARIOS", 20))
    shopper_max_turns: int = field(default_factory=lambda: _i("SHOPPER_MAX_TURNS", 6))
    max_conflict_candidates: int = field(default_factory=lambda: _i("MAX_CONFLICT_CANDIDATES", 80))
    max_stale_checks: int = field(default_factory=lambda: _i("MAX_STALE_CHECKS", 40))
    max_links: int = field(default_factory=lambda: _i("MAX_LINKS", 300))
    max_fixes: int = field(default_factory=lambda: _i("MAX_FIXES", 25))
    stale_days: int = field(default_factory=lambda: _i("STALE_DAYS", 365))

    # Triage: p > flag is flagged; review <= p <= flag is "Needs review"; p < review is dropped (kept, filterable).
    flag_threshold: float = field(default_factory=lambda: _f("FLAG_THRESHOLD", 0.85))
    review_threshold: float = field(default_factory=lambda: _f("REVIEW_THRESHOLD", 0.40))

    user_agent: str = field(
        default_factory=lambda: os.getenv("USER_AGENT", "DeltaLite/0.1 (help-center audit demo; public pages only)")
    )
    requests_per_second: float = field(default_factory=lambda: _f("REQUESTS_PER_SECOND", 1.0))
    workers: int = field(default_factory=lambda: _i("CALL_WORKERS", 4))  # parallel Claude/Drex calls inside a step

    db_path: str = field(default_factory=lambda: _path("DB_PATH", "delta_lite.db"))
    snapshot_dir: str = field(default_factory=lambda: _path("SNAPSHOT_DIR", "snapshots"))
    cors_origins: str = field(default_factory=lambda: os.getenv("CORS_ORIGINS", "*"))
    # Who may start a paid audit from the web app. No codes set means no one can (fail closed).
    access_codes: str = field(default_factory=lambda: os.getenv("ACCESS_CODES", ""))
    max_runs: int = field(default_factory=lambda: int(os.getenv("MAX_RUNS", "2")))


# Words that make a help article worth reading first when the crawl has to choose (money and policy pages).
FOCUS_WORDS = [
    "refund", "return", "fee", "cancel", "final sale", "guarantee", "commission", "shipping", "payment",
    "price", "charge", "exchange", "warranty", "policy", "buyer protection", "dispute", "deadline", "late",
]
