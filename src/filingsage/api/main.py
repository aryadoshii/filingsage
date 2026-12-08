"""FastAPI application entrypoint."""

import logging
import secrets
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import asynccontextmanager
from datetime import date
from functools import lru_cache
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from redis import Redis
from sqlalchemy import select, text

from filingsage import __version__
from filingsage.api.catalog import router as catalog_router
from filingsage.api.rate_limit import (
    RATE_LIMIT_MAX_REQUESTS,
    RATE_LIMIT_WINDOW_SECONDS,
    check_rate_limit,
)
from filingsage.config import get_settings
from filingsage.db.models import Company
from filingsage.db.session import get_engine, session_scope
from filingsage.gold import rerank
from filingsage.gold.embedding import embed_texts
from filingsage.gold.qa import Answer, answer_question
from filingsage.gold.recency import recent_since
from filingsage.gold.scope import detect_ticker
from filingsage.gold.vector_store import COLLECTION_NAME, ensure_collection, get_client
from filingsage.redis_client import redis_from_url
from filingsage.worker.tasks import ingest_watchlist

logger = logging.getLogger(__name__)


def _configure_logging() -> None:
    """uvicorn configures only its own loggers, so INFO lines from
    filingsage.* (the warm-up timing, the EDGAR limiter's recovery notice)
    were silently dropped. One handler on the package logger fixes that
    without touching uvicorn's own output."""
    package = logging.getLogger("filingsage")
    if not package.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s - %(message)s"))
        package.addHandler(handler)
        package.setLevel(logging.INFO)


_configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Once, at startup, not per-request — a standing reminder in `fly logs`
    # for as long as this remains true. See ask_question()'s docstring for
    # the full reasoning.
    logger.warning(
        "POST /qa has NO AUTHENTICATION — intentional (real JWT auth is Week "
        "3 scope, spec line 218), not an oversight. Protected only by a "
        "per-IP rate limit (%d req / %ds).",
        RATE_LIMIT_MAX_REQUESTS, RATE_LIMIT_WINDOW_SECONDS,
    )
    _ensure_vector_store()
    if get_settings().warm_models_on_startup:
        threading.Thread(target=_warm_models, name="model-warmup", daemon=True).start()
    yield


def _warm_models() -> None:
    """Load the embedding and reranker models with one tiny call each, in a
    background thread: startup isn't held up, /healthz answers immediately,
    and the first real question no longer pays the model-load cost on top
    of retrieval and the LLM call. The duration is measured and logged
    rather than assumed. Best-effort: on failure the first question simply
    loads the models itself, as before."""
    started = time.perf_counter()
    try:
        embed_texts(["warm-up"])
        rerank.warm_up()
    except Exception:
        logger.warning("startup: model warm-up failed; the first question will load them",
                       exc_info=True)
        return
    logger.info("startup: embedding + reranker models warmed in %.1fs",
                time.perf_counter() - started)


def _ensure_vector_store() -> None:
    """Create the Qdrant collection + payload indexes at startup.

    On a fresh local stack nothing has been embedded yet, so without this
    the first /qa would hit "collection not found" and return a 503 instead
    of the honest insufficient-evidence answer an empty corpus deserves.
    Best-effort: Qdrant being down at startup must not stop the API from
    serving /healthz and /internal/ingest — the worker's own
    ensure_collection() call before every upsert covers it later.
    """
    try:
        ensure_collection()
    except Exception:
        logger.warning("startup: Qdrant not reachable — collection not ensured", exc_info=True)


app = FastAPI(
    title="FilingSage",
    version=__version__,
    description=(
        "An AI research analyst that watches the companies you care about, "
        "reads every new SEC filing the moment it drops, and answers with citations."
    ),
    lifespan=lifespan,
)
app.include_router(catalog_router)


@app.get("/healthz", tags=["ops"])
def healthz() -> dict:
    """Liveness probe: 'this process is up and serving requests'.

    Deliberately does NOT check Postgres/Redis — that's a readiness concern,
    and conflating the two makes orchestrators restart a healthy app because
    a dependency blipped. Dependency checks live in /readyz below; Compose's
    healthcheck keeps using this one for exactly that reason.
    """
    settings = get_settings()
    return {"status": "ok", "service": "filingsage-api", "version": __version__, "env": settings.env}


# Each dependency check gets this long; together they run in parallel, so
# /readyz answers in about this long even when something hangs.
READINESS_TIMEOUT_SECONDS = 2.0


@lru_cache(maxsize=1)
def _readiness_redis() -> Redis:
    return redis_from_url(
        get_settings().redis_url, socket_connect_timeout=1.0, socket_timeout=1.0
    )


def _check_postgres() -> None:
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))


def _check_redis() -> None:
    _readiness_redis().ping()


def _check_qdrant() -> None:
    if not get_client().collection_exists(COLLECTION_NAME):
        raise RuntimeError(f"collection {COLLECTION_NAME!r} does not exist")


READINESS_CHECKS: dict[str, Callable[[], None]] = {
    "postgres": _check_postgres,
    "redis": _check_redis,
    "qdrant": _check_qdrant,
}


@app.get("/readyz", tags=["ops"])
def readyz() -> JSONResponse:
    """Readiness: can this API do real work right now? Checks Postgres
    (SELECT 1), Redis (PING) and Qdrant (the collection exists), in
    parallel, each bounded by READINESS_TIMEOUT_SECONDS — a hung dependency
    makes this answer "down", never makes it hang. 200 when all pass, 503
    with the failing ones marked "down". Error details go to the log, not
    the response (same rule as /qa: no internals to callers)."""
    pool = ThreadPoolExecutor(max_workers=len(READINESS_CHECKS), thread_name_prefix="readyz")
    futures = {name: pool.submit(check) for name, check in READINESS_CHECKS.items()}
    wait(futures.values(), timeout=READINESS_TIMEOUT_SECONDS)
    pool.shutdown(wait=False, cancel_futures=True)  # don't wait on a hung check

    results: dict[str, str] = {}
    for name, future in futures.items():
        if not future.done():
            logger.warning("readyz: %s check timed out after %.1fs", name, READINESS_TIMEOUT_SECONDS)
            results[name] = "down"
        elif (exc := future.exception()) is not None:
            logger.warning("readyz: %s check failed: %s: %s", name, type(exc).__name__, exc)
            results[name] = "down"
        else:
            results[name] = "ok"
    ok = all(v == "ok" for v in results.values())
    return JSONResponse(results, status_code=200 if ok else 503)


class IngestRequest(BaseModel):
    tickers: list[str] | None = None
    limit: int | None = None


@app.post("/internal/ingest", status_code=202, tags=["ops"])
def trigger_ingest(
    body: IngestRequest | None = None, x_ingest_token: str | None = Header(default=None)
) -> dict:
    """Enqueue ingest_watchlist — the endpoint the GitHub Actions cron hits every 2h.

    Auth is a shared secret, not a full auth stack: this is a single
    machine-to-machine trigger, not a user-facing route (real JWT auth lands
    Week 3 for user-facing endpoints). An unset ingest_token fails closed
    (503) rather than silently accepting any request — an empty secret must
    never mean "no auth required". A configured-but-wrong/missing token is a
    401, checked with constant-time comparison to avoid a timing side channel
    on the secret.
    """
    settings = get_settings()
    if not settings.ingest_token:
        raise HTTPException(status_code=503, detail="ingest trigger not configured")
    if not x_ingest_token or not secrets.compare_digest(x_ingest_token, settings.ingest_token):
        raise HTTPException(status_code=401, detail="invalid or missing ingest token")

    body = body or IngestRequest()
    tickers = body.tickers if body.tickers is not None else settings.default_universe
    result = ingest_watchlist.delay(tickers, body.limit)
    return {"task_id": result.id}


class QARequest(BaseModel):
    # max_length=500: generous for any real question, short enough that
    # someone can't paste a whole document in as "a question" and blow up
    # LLM context/cost.
    question: str = Field(min_length=1, max_length=500)
    ticker: str | None = None
    form_type: str | None = None
    since: date | None = None


def _client_ip(request: Request) -> str:
    """Real client IP through Fly's edge — no Cloudflare Tunnel in front of
    this app (that was the pre-Fly Oracle VM plan, README → Technical
    Decisions #21; docker-compose.prod.yml's Cloudflare comment is a leftover
    from that superseded plan, not something this app actually sits behind).
    Fly's own edge/proxy terminates TLS directly (deploy/api/fly.toml's
    [http_service]).

    Verified directly against the live deployment (temporary /internal/
    debug-headers route, curled from outside Fly's network, then removed):
      - Fly-Client-IP: exactly one value, the real originating connection
        IP. Sending a forged `Fly-Client-IP` header myself had no effect —
        Fly's edge overwrites it unconditionally with what it actually
        observed. Trustworthy.
      - X-Forwarded-For: sending a forged `X-Forwarded-For: 1.2.3.4` got
        PREPENDED ("1.2.3.4, <real ip>, <fly internal hop>") rather than
        replaced or rejected — a naive first-entry read is fully
        attacker-controlled. NOT trustworthy for anything security-relevant
        (this rate limit included) on this deployment.
      - request.client.host: always Fly's internal per-machine proxy
        sidecar (a 172.16.x.x address), never the real visitor, with or
        without Cloudflare in the picture. Kept only as a last-resort
        fallback for non-Fly environments (local dev) where neither header
        is present at all.
    """
    fly_client_ip = request.headers.get("fly-client-ip")
    if fly_client_ip:
        return fly_client_ip
    return request.client.host if request.client else "unknown"


class QAResponse(Answer):
    """The answer plus what was searched, so a client can say "Searched AMZN
    filings from the last 6 months" instead of guessing.

    scope_since is the filing-date restriction the answer came from (None =
    all dates). scope_recency is set when the question asked for recent
    results: "recent" = answered from the recent window; "expanded" = that
    found nothing, so all dates were searched.
    """

    scope_ticker: str | None = None
    scope_source: Literal["filter", "question"] | None = None
    scope_since: date | None = None
    scope_recency: Literal["recent", "expanded"] | None = None


def _infer_ticker(question: str) -> str | None:
    """Best-effort: a database hiccup here must not fail the question — it
    just falls back to searching every company."""
    try:
        with session_scope() as session:
            companies = session.execute(select(Company.ticker, Company.name)).all()
    except Exception:
        logger.warning("qa: couldn't load companies for scope detection", exc_info=True)
        return None
    return detect_ticker(question, [(t, n) for t, n in companies])


@app.post("/qa", tags=["qa"])
def ask_question(body: QARequest, request: Request) -> QAResponse:
    """Cited Q&A over embedded filing chunks (spec §6 step 4).

    NO AUTH YET — intentional, not an oversight: this is the first
    public-facing endpoint (/internal/ingest's shared-secret header is
    machine-to-machine only, not a model for a user-facing route), and
    real JWT auth is explicit Week 3 scope (spec line 218). Until then,
    the only protection is the per-IP rate limit below, plus a startup-time
    warning log (this module's lifespan handler) so the gap stays visible
    in `fly logs`, not forgotten.

    check_rate_limit() itself is wrapped in its own try/except, separate
    from answer_question()'s below — a production bug showed this endpoint
    returning a raw 500 (not the clean 503 below) because the rate limiter
    call sat OUTSIDE the try/except entirely, so its own failure (Redis
    unreachable/misconfigured) bypassed all error handling. FAIL CLOSED
    here (503, not "skip the check and serve anyway"): this endpoint has no
    other auth, so the rate limit is the only cap on cost/abuse exposure —
    serving requests unchecked during exactly the moment that cap breaks is
    the wrong failure mode for an unauthenticated, LLM-backed endpoint.
    """
    try:
        allowed = check_rate_limit(_client_ip(request))
    except Exception:
        logger.exception("qa: rate limiter failed — failing closed (no other auth on this endpoint)")
        raise HTTPException(status_code=503, detail="Q&A is temporarily unavailable") from None

    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Rate limit exceeded — max {RATE_LIMIT_MAX_REQUESTS} "
                f"requests per {RATE_LIMIT_WINDOW_SECONDS}s."
            ),
        )

    ticker, source = (body.ticker.upper(), "filter") if body.ticker else (None, None)
    if ticker is None:
        ticker = _infer_ticker(body.question)
        source = "question" if ticker else None

    prefer_since = None if body.since else recent_since(body.question, form_type=body.form_type)
    searched: list[date | None] = [body.since]
    try:
        answer = answer_question(
            body.question, ticker=ticker, form_type=body.form_type, since=body.since,
            prefer_since=prefer_since, on_searched=searched.append,
        )
        recency = None
        if prefer_since is not None:
            recency = "recent" if searched[-1] == prefer_since else "expanded"
        return QAResponse(
            **answer.model_dump(), scope_ticker=ticker, scope_source=source,
            scope_since=searched[-1], scope_recency=recency,
        )
    except Exception:
        # Never leak internals (LLM/Qdrant errors, stack traces) to the
        # caller — log the real exception server-side, return a generic 503.
        logger.exception("qa: answer_question failed")
        raise HTTPException(status_code=503, detail="Q&A is temporarily unavailable") from None
