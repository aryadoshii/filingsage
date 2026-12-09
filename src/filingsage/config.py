"""Typed application settings, loaded from environment variables (12-factor).

Defaults point at the Docker Compose service names so containers work with
zero configuration; a local `.env` file overrides them for host-side runs.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+psycopg://filingsage:filingsage@postgres:5432/filingsage"
    redis_url: str = "redis://redis:6379/0"

    # SEC EDGAR fair-access policy requires a declared User-Agent with a
    # real contact. Used by the EDGAR connector; must be set before ingestion.
    sec_contact_email: str = "change-me@example.com"

    # Shared secret for POST /internal/ingest (called by the GitHub Actions
    # cron every 2h, increment 5). Empty by default so an unconfigured
    # deployment fails closed (503), never open (spec: never let an empty
    # secret mean "no auth required").
    ingest_token: str = ""

    # Spec's 10-ticker default watchlist — used when /internal/ingest is
    # called without an explicit tickers list (the cron's normal case).
    default_universe: list[str] = [
        "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN",
        "META", "TSLA", "JPM", "V", "UNH",
    ]

    # Gold-layer hybrid vector store. REST API, not gRPC — port 6333.
    # Default is the Compose service (localhost-first, Technical Decisions
    # #30), same convention as database_url/redis_url above; a host-side
    # run sets QDRANT_URL=http://localhost:6333 in .env. The API key is only
    # for a managed cluster (Qdrant Cloud) — a local Qdrant has no auth, so
    # it stays empty and get_client() sends none.
    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: str = ""

    # Cited Q&A (gold/qa.py, Week 2 increment 4). Groq is primary (spec:
    # Llama 3.3 70B) — free/fast inference; Gemini Flash is the fallback on
    # Groq failure/timeout/rate-limit. Both empty by default; qa.py doesn't
    # validate these upfront the same way EdgarClient validates
    # sec_contact_email, since each provider's SDK rejects a bad/missing key
    # on first call, and a missing key on ONE provider shouldn't prevent the
    # other from working.
    groq_api_key: str = ""
    gemini_api_key: str = ""
    # Longest one language-model call may take before /qa gives up on that
    # provider and tries the next (decision #46). A safety cap, not a measured
    # figure: it only has to be longer than a healthy answer and short enough
    # that a hung provider can't hold a request.
    llm_timeout_seconds: float = 30.0

    # Scheduled ingestion (Celery beat, Technical Decisions #31): how many of
    # each ticker's most recent filings a scheduled run considers. EDGAR's
    # "recent" window is newest-first and the dedupe gate skips anything
    # already known, so a cap still catches every NEW filing — it only bounds
    # how far back the very first run reaches (~100 filings per ticker
    # uncapped, a long first embedding run on a laptop).
    ingest_limit_per_ticker: int = 20

    # Load the embedding + reranker models in a background thread when the
    # API starts, so the first question doesn't pay for it. Tests turn it
    # off (tests/conftest.py) — they must never load models.
    warm_models_on_startup: bool = True

    # Local data lake root (gitignored). Prod uses R2 — same layout, different root.
    data_dir: Path = Path("data")

    @property
    def bronze_dir(self) -> Path:
        return self.data_dir / "bronze"


@lru_cache
def get_settings() -> Settings:
    """Cached singleton — settings are read once per process."""
    return Settings()