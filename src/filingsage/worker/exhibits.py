"""Fetch press releases for earnings 8-Ks already in the database —
`cli backfill-exhibits`. New filings get theirs in fetch_filing.

Bronze only: afterwards `rebuild --with-exhibit` parses, chunks and embeds
them. Safe to re-run: a filing whose exhibit is on disk is skipped without a
request, and one whose index lists none is answered from the saved index page.
Requests go through the shared EDGAR rate limiter like every other one; the
batches and pauses only keep a long run from holding that budget continuously.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import select

from filingsage.connectors.edgar import wants_press_release
from filingsage.db.events import emit_event
from filingsage.db.models import Company, Filing, FilingStatus
from filingsage.db.session import session_scope
from filingsage.worker import tasks
from filingsage.worker.rebuild import _known_tickers
from filingsage.worker.retry import MAX_RETRIES, describe_error, is_transient, retry_delay

BACKFILL_BATCH_SIZE = 10
BACKFILL_BATCH_DELAY_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class Candidate:
    accession_no: str
    ticker: str


@dataclass
class BackfillReport:
    fetched: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)  # already in bronze
    none_listed: list[str] = field(default_factory=list)  # index has no Exhibit 99.1
    failed: list[tuple[str, str]] = field(default_factory=list)  # (accession, error)


def plan_backfill(tickers: list[str] | None = None) -> list[Candidate]:
    """Earnings 8-Ks (item 2.02) already downloaded, oldest first. Ones still
    at `discovered` get their exhibit from fetch_filing."""
    with session_scope() as session:
        query = (
            select(Filing, Company.ticker)
            .join(Company, Company.cik == Filing.cik)
            .where(Filing.form_type == "8-K", Filing.status != FilingStatus.DISCOVERED.value)
            .order_by(Company.ticker, Filing.filed_at, Filing.id)
        )
        if tickers is not None:
            query = query.where(Company.ticker.in_(_known_tickers(session, tickers)))
        return [
            Candidate(filing.accession_no, ticker)
            for filing, ticker in session.execute(query).all()
            if wants_press_release(filing.form_type, filing.items)
        ]


def _fetch_one(accession_no: str, connector) -> str:
    """'fetched', 'present' or 'none'. The column and its event commit together."""
    with session_scope() as session:
        filing = session.scalar(select(Filing).where(Filing.accession_no == accession_no))
        existing = tasks.exhibit_path(filing)
        if existing is not None and existing.exists():
            return "present"
        company = session.get(Company, filing.cik)
        path = connector.fetch_press_release(tasks._ref_for(filing, company))
        if path is None:
            return "none"
        filing.exhibit_document = path.name
        emit_event(session, "filing.exhibit_fetched", accession_no,
                   {"document": path.name, "bytes": path.stat().st_size})
    return "fetched"


def backfill(
    candidates: list[Candidate],
    *,
    batch_size: int = BACKFILL_BATCH_SIZE,
    batch_delay_seconds: float = BACKFILL_BATCH_DELAY_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] = lambda message: None,
) -> BackfillReport:
    """Fetch each candidate's exhibit. A transient error is retried on the
    pipeline's backoff; the last failure records filing.failed and the run
    carries on."""
    report = BackfillReport()
    connector = tasks._connector()
    for start in range(0, len(candidates), batch_size):
        if start:
            sleep(batch_delay_seconds)
        for candidate in candidates[start : start + batch_size]:
            acc = candidate.accession_no
            for retries in range(MAX_RETRIES + 1):
                try:
                    outcome = _fetch_one(acc, connector)
                except Exception as exc:  # noqa: BLE001 — record it and carry on
                    if is_transient(exc) and retries < MAX_RETRIES:
                        sleep(retry_delay(retries))
                        continue
                    tasks._record_failure(
                        "filing.failed", acc, tasks._failure_payload("exhibit", exc, retries + 1)
                    )
                    report.failed.append((acc, describe_error(exc)))
                else:
                    {"fetched": report.fetched, "present": report.present,
                     "none": report.none_listed}[outcome].append(acc)
                break
        progress(f"{min(start + batch_size, len(candidates))}/{len(candidates)} filings checked "
                 f"({len(report.fetched)} fetched, {len(report.present)} already there, "
                 f"{len(report.none_listed)} without a 99.1, {len(report.failed)} failed)")
    return report
