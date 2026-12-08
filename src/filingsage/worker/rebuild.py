"""Re-derive silver, chunks and vectors from bronze — `cli rebuild`.

Bronze is the immutable source; everything after it is derived, so a change
to parsing or chunking is rolled out by running those steps again, with no
EDGAR requests. Runs in the calling process, one filing at a time, in
batches with a pause between them: chunk_and_embed's memory use is what
OOM-killed the worker before (decision #26).

Safe to interrupt and re-run. For each filing:
  1. parse bronze into a new silver file (atomic write);
  2. in ONE transaction, drop the filing's chunk rows and set it to `parsed`
     — persist_chunks never overwrites an existing row, so old rows must be
     gone before re-chunking;
  3. run chunk_and_embed, which deletes the filing's Qdrant points before
     upserting the new ones.
Interrupted after step 2, a filing is honestly `parsed`: re-running rebuild,
or the reconciler, finishes it.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, func, select

from filingsage.config import get_settings
from filingsage.db.events import emit_event
from filingsage.db.models import Chunk, Company, Filing, FilingStatus
from filingsage.db.session import session_scope
from filingsage.parsing.coverage import EXPECTED_SECTIONS, FilingCoverage, measure
from filingsage.parsing.silver import ParseQuarantineError, parse_to_silver
from filingsage.worker.tasks import _ref_for, chunk_and_embed, exhibit_path, parsed_payload

REBUILD_BATCH_SIZE = 5
REBUILD_BATCH_DELAY_SECONDS = 20.0

# discovered/fetched filings are still on their way through the pipeline and
# will be parsed by the current code anyway.
_REBUILDABLE = (
    FilingStatus.PARSED.value,
    FilingStatus.EMBEDDED.value,
    FilingStatus.QUARANTINED.value,
)


@dataclass(frozen=True, slots=True)
class Target:
    accession_no: str
    ticker: str
    form_type: str
    status: str
    bronze_present: bool
    chunks: int


@dataclass
class RebuildReport:
    rebuilt: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (accession, why)
    failed: list[tuple[str, str]] = field(default_factory=list)
    stripped: Counter = field(default_factory=Counter)
    chunks_before: int = 0  # of the filings rebuilt
    chunks_after: int = 0


def _known_tickers(session, tickers: list[str]) -> set[str]:
    wanted = {t.upper() for t in tickers}
    known = set(session.scalars(select(Company.ticker).where(Company.ticker.in_(wanted))))
    if wanted - known:
        raise ValueError(f"not tracked: {', '.join(sorted(wanted - known))}")
    return wanted


def coverage_of_bronze(
    tickers: list[str] | None = None,
) -> tuple[list[FilingCoverage], list[str]]:
    """Section coverage of every 10-K/10-Q (None = every company), measured
    from bronze with the current parser. Read-only. Also returns the accession
    numbers that have no bronze file, so they aren't silently left out."""
    results: list[FilingCoverage] = []
    absent: list[str] = []
    with session_scope() as session:
        query = (
            select(Filing, Company)
            .join(Company, Company.cik == Filing.cik)
            .where(Filing.form_type.in_(EXPECTED_SECTIONS))
            .order_by(Company.ticker, Filing.filed_at, Filing.id)
        )
        if tickers is not None:
            query = query.where(Company.ticker.in_(_known_tickers(session, tickers)))
        for filing, company in session.execute(query).all():
            path = Path(filing.r2_bronze_key) if filing.r2_bronze_key else None
            if path is None or not path.exists():
                absent.append(filing.accession_no)
                continue
            results.append(measure(
                path.read_text(encoding="utf-8", errors="replace"),
                ticker=company.ticker, company=company.name, accession_no=filing.accession_no,
                form_type=filing.form_type, filed_at=filing.filed_at,
            ))
    return results, absent


def _bronze_present(filing: Filing) -> bool:
    release = exhibit_path(filing)
    return bool(filing.r2_bronze_key) and Path(filing.r2_bronze_key).exists() \
        and (release is None or release.exists())


def plan_rebuild(tickers: list[str] | None = None, *, with_exhibit: bool = False) -> list[Target]:
    """The filings a rebuild would process (None = every company), oldest
    filing first. `with_exhibit` keeps only those holding a press release.
    Read-only. Raises ValueError for an untracked ticker."""
    with session_scope() as session:
        wanted = None if tickers is None else _known_tickers(session, tickers)
        chunk_counts = dict(
            session.execute(select(Chunk.filing_id, func.count()).group_by(Chunk.filing_id)).all()
        )
        query = (
            select(Filing, Company.ticker)
            .join(Company, Company.cik == Filing.cik)
            .where(Filing.status.in_(_REBUILDABLE))
            .order_by(Company.ticker, Filing.filed_at, Filing.id)
        )
        if tickers is not None:
            query = query.where(Company.ticker.in_(wanted))
        if with_exhibit:
            query = query.where(Filing.exhibit_document.is_not(None))
        return [
            Target(
                accession_no=f.accession_no, ticker=ticker, form_type=f.form_type, status=f.status,
                bronze_present=_bronze_present(f),
                chunks=chunk_counts.get(f.id, 0),
            )
            for f, ticker in session.execute(query).all()
        ]


def _reparse(accession_no: str) -> dict[str, int]:
    """Steps 1 and 2. Raises ParseQuarantineError before changing anything in
    the database, so a filing that no longer parses keeps what it had."""
    with session_scope() as session:
        filing = session.scalar(select(Filing).where(Filing.accession_no == accession_no))
        company = session.get(Company, filing.cik)
        result = parse_to_silver(
            Path(filing.r2_bronze_key), _ref_for(filing, company), get_settings().data_dir / "silver",
            exhibit_path=exhibit_path(filing),
        )
        session.execute(delete(Chunk).where(Chunk.filing_id == filing.id))
        filing.status = FilingStatus.PARSED.value
        filing.r2_silver_key = str(result.silver_path)
        filing.updated_at = func.now()  # fresh, so the reconciler leaves it alone for now
        emit_event(session, "filing.parsed", accession_no,
                   {**parsed_payload(result), "rebuild": True})
    return result.stripped


def _chunk_count(accession_no: str) -> int:
    with session_scope() as session:
        return session.scalar(
            select(func.count(Chunk.id)).join(Filing, Filing.id == Chunk.filing_id)
            .where(Filing.accession_no == accession_no)
        ) or 0


def rebuild(
    targets: list[Target],
    *,
    batch_size: int = REBUILD_BATCH_SIZE,
    batch_delay_seconds: float = REBUILD_BATCH_DELAY_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] = lambda message: None,
) -> RebuildReport:
    """Rebuild each target. One filing failing never stops the rest."""
    report = RebuildReport()
    for start in range(0, len(targets), batch_size):
        if start:
            sleep(batch_delay_seconds)
        for target in targets[start : start + batch_size]:
            acc = target.accession_no
            if not target.bronze_present:
                report.skipped.append((acc, "bronze file missing (see recover-stale)"))
                continue
            try:
                stripped = _reparse(acc)
                chunk_and_embed(acc)
            except ParseQuarantineError as exc:
                report.skipped.append((acc, f"doesn't parse, left as it was: {exc}"))
                continue
            except Exception as exc:  # noqa: BLE001 — report it and carry on
                report.failed.append((acc, f"{type(exc).__name__}: {exc}"))
                continue
            report.rebuilt.append(acc)
            report.stripped.update(stripped)
            report.chunks_before += target.chunks
            report.chunks_after += _chunk_count(acc)
        progress(f"{min(start + batch_size, len(targets))}/{len(targets)} filings processed "
                 f"({len(report.rebuilt)} rebuilt, {len(report.skipped)} skipped, "
                 f"{len(report.failed)} failed)")
    return report
