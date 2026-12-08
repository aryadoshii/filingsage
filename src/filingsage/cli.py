"""Command-line entrypoints. Thin by design: parse args, wire dependencies,
call library code, print. All logic lives in the library where tests reach it."""

import argparse
import time
from collections.abc import Sequence
from datetime import date

from filingsage.config import get_settings
from filingsage.connectors import EdgarClient, EdgarConnector, FilingRef
from filingsage.connectors.edgar import wants_press_release
from filingsage.connectors.rate_limit import shared_edgar_limiter
from filingsage.db import queries
from filingsage.db.session import session_scope
from filingsage.financials.audit import audit_report
from filingsage.gold.qa import answer_question, resolve_citations
from filingsage.gold.retrieval import search
from filingsage.parsing.coverage import report as coverage_report
from filingsage.parsing.silver import ParseQuarantineError, parse_to_silver
from filingsage.worker.exhibits import (
    BACKFILL_BATCH_DELAY_SECONDS,
    BACKFILL_BATCH_SIZE,
    backfill,
    plan_backfill,
)
from filingsage.worker.rebuild import (
    REBUILD_BATCH_DELAY_SECONDS,
    REBUILD_BATCH_SIZE,
    coverage_of_bronze,
    plan_rebuild,
    rebuild,
)
from filingsage.worker.recovery import (
    RECOVERY_BATCH_DELAY_SECONDS,
    RECOVERY_BATCH_SIZE,
    reconcile_stuck_filings,
    recover_stale_filings,
)
from filingsage.worker.tasks import ingest_watchlist, refresh_company


def _build_connector() -> EdgarConnector:
    """Same shared EDGAR budget as the worker: a CLI run while the pipeline is
    busy counts against the one global rate, not a fresh one of its own."""
    settings = get_settings()
    client = EdgarClient(contact_email=settings.sec_contact_email, limiter=shared_edgar_limiter())
    return EdgarConnector(client, bronze_dir=settings.bronze_dir)


def _group(filings: list[FilingRef]) -> dict[str, list[FilingRef]]:
    by_ticker: dict[str, list[FilingRef]] = {}
    for f in filings:
        by_ticker.setdefault(f.ticker, []).append(f)
    return by_ticker


def cmd_discover(args: argparse.Namespace) -> None:
    connector = _build_connector()
    filings = connector.discover(args.tickers, since=args.since)
    by_ticker = _group(filings)
    for ticker in dict.fromkeys(t.upper() for t in args.tickers):
        rows = by_ticker.get(ticker, [])
        print(f"\n{ticker}: {len(rows)} filings (10-K/10-Q/8-K) in EDGAR's recent window")
        for f in rows[:5]:
            print(f"  {f.filed_at}  {f.form_type:<5} {f.accession_number}  {f.primary_document}")
        if len(rows) > 5:
            print(f"  ... and {len(rows) - 5} more")
    print(f"\nBronze snapshots written under: {get_settings().bronze_dir}")


def cmd_fetch(args: argparse.Namespace) -> None:
    connector = _build_connector()
    filings = connector.discover(args.tickers, since=args.since)
    for ticker, rows in _group(filings).items():
        print(f"\n{ticker}: fetching {min(args.limit, len(rows))} of {len(rows)} filings")
        for ref in rows[: args.limit]:  # newest first, per EDGAR's ordering
            path = connector.fetch_raw(ref)
            size_kb = path.stat().st_size / 1024
            print(f"  {ref.filed_at}  {ref.form_type:<5} -> {path} ({size_kb:.0f} KB)")


def cmd_parse(args: argparse.Namespace) -> None:
    settings = get_settings()
    connector = _build_connector()
    filings = connector.discover(args.tickers, since=args.since)
    for ticker, rows in _group(filings).items():
        print(f"\n{ticker}: parsing {min(args.limit, len(rows))} of {len(rows)} filings")
        for ref in rows[: args.limit]:
            bronze_path = connector.fetch_raw(ref)
            release = (connector.fetch_press_release(ref)
                       if wants_press_release(ref.form_type, ref.items) else None)
            try:
                result = parse_to_silver(
                    bronze_path, ref, settings.data_dir / "silver", exhibit_path=release
                )
            except ParseQuarantineError as exc:
                print(f"  {ref.filed_at}  {ref.form_type:<5} QUARANTINED — {exc}")
                continue
            note = f" ({result.duplicate_count} dup dropped)" if result.duplicate_count else ""
            print(
                f"  {ref.filed_at}  {ref.form_type:<5} -> {result.silver_path.name} "
                f"({result.section_count} sections{note})"
            )


def cmd_ingest(args: argparse.Namespace) -> None:
    result = ingest_watchlist.delay(args.tickers, args.limit)
    tickers = ", ".join(t.upper() for t in args.tickers)
    print(f"Enqueued ingest_watchlist task {result.id} for {tickers}")
    print("The worker consumes it asynchronously — follow progress with:")
    print("  docker compose logs -f worker")


def cmd_search(args: argparse.Namespace) -> None:
    results = search(
        args.query,
        ticker=args.ticker,
        form_type=args.form_type,
        since=args.since,
        limit=args.limit,
    )
    if not results:
        print("No results.")
        return
    for i, r in enumerate(results, start=1):
        snippet = r.text[:160].replace("\n", " ")
        if len(r.text) > 160:
            snippet += "..."
        print(
            f"{i:>2}. [{r.fusion_score:.4f}] {r.ticker} {r.form_type} {r.filed_at} "
            f"{r.section} ({r.accession_number})"
        )
        print(f"    {snippet}")


def cmd_recover_stale(args: argparse.Namespace) -> None:
    plan = recover_stale_filings(
        dry_run=args.dry_run,
        batch_size=args.batch_size,
        batch_delay_seconds=args.batch_delay,
    )
    verb = "Would reset" if args.dry_run else "Reset"
    print(f"{len(plan.intact)} filing(s) intact on disk — left untouched.")
    print(f"{verb} {len(plan.reset)} filing(s) to DISCOVERED (bronze missing).")
    if args.dry_run:
        if plan.reset:
            print("\nRe-run without --dry-run to reset these and re-enqueue fetch_filing:")
            for accession_no in plan.reset[:20]:
                print(f"  {accession_no}")
            if len(plan.reset) > 20:
                print(f"  ... and {len(plan.reset) - 20} more")
    elif plan.reset:
        print(
            f"\nRe-enqueued fetch_filing for all {len(plan.reset)} in batches of "
            f"{args.batch_size}, {args.batch_delay:.0f}s apart — this will take "
            f"roughly {(len(plan.reset) / args.batch_size) * args.batch_delay / 60:.0f} "
            "minutes to finish enqueueing."
        )


def cmd_reconcile(args: argparse.Namespace) -> None:
    """Run the reconciler once now — the same pass beat runs every 30 min."""
    result = reconcile_stuck_filings()
    print(f"Re-queued {len(result.requeued)} stuck filing(s)"
          + (f" ({len(result.reset)} reset to re-download: file missing on disk)." if result.reset else "."))
    if result.needs_attention:
        print(f"{result.needs_attention} filing(s) need attention: failed 3+ times, not retried.")
    if result.remaining:
        print(f"{result.remaining} more stuck filing(s) left for the next run (cap per run).")


def cmd_refresh_company(args: argparse.Namespace) -> None:
    """Rebuild a company's profile + XBRL financials now, in this process
    (the worker does the same automatically after a new 10-K/10-Q)."""
    connector = _build_connector()
    for ticker in args.tickers:
        cik, _name = connector.resolve(ticker)
        result = refresh_company(cik)
        print(
            f"{ticker.upper()}: {result['facts']} financial facts stored, "
            f"{result.get('items_backfilled', 0)} 8-K item codes backfilled"
        )


def cmd_audit_financials(args: argparse.Namespace) -> None:
    """Print every stored figure with its source, then the data notes — reads
    the database only, no EDGAR requests."""
    with session_scope() as session:
        detail = queries.company_detail(session, args.ticker)
        if detail is None:
            raise SystemExit(f"{args.ticker.upper()} isn't tracked. Track it first: "
                             f"python -m filingsage.cli ingest {args.ticker.upper()}")
        facts = queries.company_facts(session, detail.cik)
        print(audit_report(ticker=detail.ticker, name=detail.name, cik=detail.cik, facts=facts,
                           period=args.period, limit=args.limit))


def cmd_audit_coverage(args: argparse.Namespace) -> None:
    """Measure how much 10-K/10-Q text lands in sections — reads the database
    and bronze only, changes nothing."""
    try:
        results, absent = coverage_of_bronze(args.tickers)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(coverage_report(results))
    if absent:
        print(f"\nNo bronze file, not measured: {', '.join(absent)}")


def cmd_backfill_exhibits(args: argparse.Namespace) -> None:
    """Download Exhibit 99.1 for earnings 8-Ks already held (worker/exhibits.py)."""
    try:
        candidates = plan_backfill(args.tickers)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(f"{len(candidates)} earnings 8-K(s) (item 2.02) to check.")
    if args.dry_run:
        counts: dict[str, int] = {}
        for c in candidates:
            counts[c.ticker] = counts.get(c.ticker, 0) + 1
        for ticker, n in counts.items():
            print(f"  {ticker:6} {n:4}")
        print("Dry run: nothing downloaded.")
        return

    started = time.monotonic()
    report = backfill(
        candidates, batch_size=args.batch_size, batch_delay_seconds=args.batch_delay,
        progress=lambda m: print(f"[{time.monotonic() - started:6.0f}s] {m}", flush=True),
    )
    print(f"\nFetched {len(report.fetched)}, already there {len(report.present)}, "
          f"no Exhibit 99.1 listed {len(report.none_listed)}, failed {len(report.failed)} "
          f"in {time.monotonic() - started:.0f}s.")
    for accession_no in report.none_listed:
        print(f"  {accession_no}: no Exhibit 99.1")
    for accession_no, why in report.failed:
        print(f"  {accession_no}: {why}")
    if report.fetched:
        print("\nNext: python -m filingsage.cli rebuild --all --with-exhibit")
    if report.failed:
        raise SystemExit(1)


def cmd_rebuild(args: argparse.Namespace) -> None:
    """Re-parse, re-chunk and re-embed from bronze (worker/rebuild.py)."""
    try:
        targets = plan_rebuild(None if args.all else args.tickers, with_exhibit=args.with_exhibit)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    present = [t for t in targets if t.bronze_present]
    print(f"{len(targets)} filing(s) selected, {sum(t.chunks for t in targets)} chunks today; "
          f"{len(targets) - len(present)} without a bronze file.")
    if args.dry_run:
        by_ticker: dict[str, list] = {}
        for t in present:
            by_ticker.setdefault(t.ticker, []).append(t)
        for ticker, rows in by_ticker.items():
            print(f"  {ticker:6} {len(rows):4} filings  {sum(r.chunks for r in rows):6} chunks")
        print("Dry run: nothing changed.")
        return

    started = time.monotonic()
    report = rebuild(
        targets, batch_size=args.batch_size, batch_delay_seconds=args.batch_delay,
        progress=lambda m: print(f"[{time.monotonic() - started:6.0f}s] {m}", flush=True),
    )
    elapsed = time.monotonic() - started
    print(f"\nRebuilt {len(report.rebuilt)}, skipped {len(report.skipped)}, "
          f"failed {len(report.failed)} in {elapsed / 60:.1f} min.")
    print(f"Chunks for rebuilt filings: {report.chunks_before} -> {report.chunks_after}")
    print("Page furniture removed: "
          + (", ".join(f"{k} {v}" for k, v in report.stripped.items()) or "none"))
    for accession_no, why in [*report.skipped, *report.failed]:
        print(f"  {accession_no}: {why}")
    if report.failed:
        raise SystemExit(1)


def cmd_ask(args: argparse.Namespace) -> None:
    result = answer_question(
        args.query, ticker=args.ticker, form_type=args.form_type, since=args.since
    )

    print(result.answer)
    print(f"\nConfidence: {result.confidence}  |  Insufficient evidence: {result.insufficient_evidence}")

    if not result.claims:
        return

    all_chunk_ids = sorted({cid for claim in result.claims for cid in claim.chunk_ids})
    citations = resolve_citations(all_chunk_ids)

    print("\nClaims:")
    for claim in result.claims:
        print(f"  - {claim.text}")
        for cid in claim.chunk_ids:
            citation = citations.get(cid)
            if citation is None:
                print(f"      [chunk {cid}] (not found — is DATABASE_URL pointed at the "
                      "same DB the embeddings came from?)")
                continue
            print(
                f"      [chunk {cid}] {citation.ticker} {citation.form_type} "
                f"{citation.filed_at} {citation.section} ({citation.accession_number})"
            )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m filingsage.cli",
        description="FilingSage ingestion commands (SEC EDGAR).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_discover = sub.add_parser("discover", help="List recent 10-K/10-Q/8-K filings per ticker")
    p_discover.add_argument("tickers", nargs="+", help="Ticker symbols, e.g. AAPL MSFT NVDA")
    p_discover.add_argument("--since", type=date.fromisoformat, default=None,
                            help="Only filings on/after this date (YYYY-MM-DD)")
    p_discover.set_defaults(func=cmd_discover)

    p_fetch = sub.add_parser("fetch", help="Discover, then download primary documents to bronze")
    p_fetch.add_argument("tickers", nargs="+", help="Ticker symbols, e.g. AAPL MSFT NVDA")
    p_fetch.add_argument("--since", type=date.fromisoformat, default=None,
                         help="Only filings on/after this date (YYYY-MM-DD)")
    p_fetch.add_argument("--limit", type=int, default=3,
                         help="Most recent filings to fetch per ticker (default 3)")
    p_fetch.set_defaults(func=cmd_fetch)

    p_parse = sub.add_parser("parse", help="Discover, fetch, and parse into sectioned silver Parquet")
    p_parse.add_argument("tickers", nargs="+", help="Ticker symbols, e.g. AAPL MSFT NVDA")
    p_parse.add_argument("--since", type=date.fromisoformat, default=None,
                         help="Only filings on/after this date (YYYY-MM-DD)")
    p_parse.add_argument("--limit", type=int, default=3,
                         help="Most recent filings to parse per ticker (default 3)")
    p_parse.set_defaults(func=cmd_parse)

    p_ingest = sub.add_parser(
        "ingest", help="Enqueue discover->fetch->parse for a watchlist (worker-side pipeline)"
    )
    p_ingest.add_argument("tickers", nargs="+", help="Ticker symbols, e.g. AAPL MSFT NVDA")
    p_ingest.add_argument("--limit", type=int, default=None,
                          help="Most recent filings to ingest per ticker (default: all discovered)")
    p_ingest.set_defaults(func=cmd_ingest)

    p_search = sub.add_parser(
        "search", help="Hybrid dense+sparse search over embedded filing chunks (spec §6)"
    )
    p_search.add_argument("query", help="Free-text query")
    p_search.add_argument("--ticker", default=None, help="Restrict to one ticker, e.g. GOOGL")
    p_search.add_argument("--form-type", default=None, dest="form_type",
                          help="Restrict to one form type, e.g. 10-K")
    p_search.add_argument("--since", type=date.fromisoformat, default=None,
                          help="Only filings on/after this date (YYYY-MM-DD)")
    p_search.add_argument("--limit", type=int, default=10,
                          help="Max results to print (default 10; spec default is 40)")
    p_search.set_defaults(func=cmd_search)

    p_recover = sub.add_parser(
        "recover-stale",
        help=(
            "Reset filings whose bronze/silver were lost on disk (e.g. a "
            "destroyed/recreated volume) back to DISCOVERED and re-enqueue "
            "fetch_filing — see README → Technical Decisions #27"
        ),
    )
    p_recover.add_argument(
        "--dry-run", action="store_true",
        help="Report what would be reset/re-enqueued without changing anything",
    )
    p_recover.add_argument(
        "--batch-size", type=int, default=RECOVERY_BATCH_SIZE,
        help=f"fetch_filing tasks to enqueue per batch (default {RECOVERY_BATCH_SIZE})",
    )
    p_recover.add_argument(
        "--batch-delay", type=float, default=RECOVERY_BATCH_DELAY_SECONDS,
        help=f"Seconds to wait between batches (default {RECOVERY_BATCH_DELAY_SECONDS:.0f})",
    )
    p_recover.set_defaults(func=cmd_recover_stale)

    p_reconcile = sub.add_parser(
        "reconcile",
        help=(
            "Re-enqueue filings stuck for 30+ minutes (what beat runs every 30 min) — "
            "see docs/decisions.md #37"
        ),
    )
    p_reconcile.set_defaults(func=cmd_reconcile)

    p_refresh = sub.add_parser(
        "refresh-company",
        help="Fetch a company's profile and XBRL financials from EDGAR now",
    )
    p_refresh.add_argument("tickers", nargs="+", help="Ticker symbols, e.g. AAPL MSFT")
    p_refresh.set_defaults(func=cmd_refresh_company)

    p_audit = sub.add_parser(
        "audit-financials",
        help="Every stored financial figure with its XBRL concept, derived flag and source "
             "filing, then data-quality notes",
    )
    p_audit.add_argument("ticker", help="Ticker symbol, e.g. GOOGL")
    p_audit.add_argument("--period", choices=("quarter", "annual"), default="quarter")
    p_audit.add_argument("--limit", type=int, default=8, help="Latest periods per metric (default 8)")
    p_audit.set_defaults(func=cmd_audit_financials)

    p_coverage = sub.add_parser(
        "audit-coverage",
        help="Share of each 10-K/10-Q's text that lands in a section (read-only)",
    )
    p_coverage.add_argument("--tickers", nargs="+", help="Default: every tracked company")
    p_coverage.set_defaults(func=cmd_audit_coverage)

    p_backfill = sub.add_parser(
        "backfill-exhibits",
        help="Download Exhibit 99.1 (the earnings press release) for 8-Ks already held",
    )
    p_backfill.add_argument("--tickers", nargs="+", help="Default: every tracked company")
    p_backfill.add_argument("--batch-size", type=int, default=BACKFILL_BATCH_SIZE,
                            help=f"Filings per batch (default {BACKFILL_BATCH_SIZE})")
    p_backfill.add_argument("--batch-delay", type=float, default=BACKFILL_BATCH_DELAY_SECONDS,
                            help=f"Seconds between batches (default {BACKFILL_BATCH_DELAY_SECONDS:.0f})")
    p_backfill.add_argument("--dry-run", action="store_true",
                            help="List what would be checked without downloading")
    p_backfill.set_defaults(func=cmd_backfill_exhibits)

    p_rebuild = sub.add_parser(
        "rebuild",
        help="Re-parse bronze, re-chunk and re-embed (after a parsing or chunking change)",
    )
    which = p_rebuild.add_mutually_exclusive_group(required=True)
    which.add_argument("--tickers", nargs="+", help="Only these companies")
    which.add_argument("--all", action="store_true", help="Every tracked company")
    p_rebuild.add_argument("--with-exhibit", action="store_true",
                           help="Only filings that hold a press release (Exhibit 99.1)")
    p_rebuild.add_argument("--batch-size", type=int, default=REBUILD_BATCH_SIZE,
                           help=f"Filings per batch (default {REBUILD_BATCH_SIZE})")
    p_rebuild.add_argument("--batch-delay", type=float, default=REBUILD_BATCH_DELAY_SECONDS,
                           help=f"Seconds between batches (default {REBUILD_BATCH_DELAY_SECONDS:.0f})")
    p_rebuild.add_argument("--dry-run", action="store_true",
                           help="List what would be rebuilt without changing anything")
    p_rebuild.set_defaults(func=cmd_rebuild)

    p_ask = sub.add_parser(
        "ask", help="Cited Q&A over embedded filing chunks (spec §6 step 4, straight RAG)"
    )
    p_ask.add_argument("query", help="Free-text question")
    p_ask.add_argument("--ticker", default=None, help="Restrict to one ticker, e.g. GOOGL")
    p_ask.add_argument("--form-type", default=None, dest="form_type",
                       help="Restrict to one form type, e.g. 10-K")
    p_ask.add_argument("--since", type=date.fromisoformat, default=None,
                       help="Only filings on/after this date (YYYY-MM-DD)")
    p_ask.set_defaults(func=cmd_ask)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()