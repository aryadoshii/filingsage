"""Record a trimmed copy of a company's SEC companyfacts for golden tests.

    python scripts/record_xbrl_fixture.py AAPL [JPM GOOGL ...]

Downloads the company's XBRL companyfacts through the project's EdgarClient
(declared User-Agent, the shared Redis rate limit, backoff), keeps only what
financials/xbrl.py reads — the concepts listed in METRICS, from 10-K/10-Q
filings, for the last three fiscal years plus the quarters since — and
writes tests/fixtures/xbrl/<TICKER>.json. The full document is several MB;
the trimmed one must stay under MAX_BYTES so it can live in the repo.

Run from the host with the stack up (Redis on localhost for the shared
limiter) and SEC_CONTACT_EMAIL set in .env. Golden tests assert only values
someone has checked against the filing text, with the accession number
next to each (tests/test_xbrl_golden.py) — re-recording can change what a
fixture contains, so re-check those values when you do.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from filingsage.config import get_settings
from filingsage.connectors import EdgarClient, EdgarConnector
from filingsage.connectors.edgar import COMPANY_FACTS_URL
from filingsage.connectors.rate_limit import shared_edgar_limiter
from filingsage.financials.xbrl import ANNUAL_FORMS, METRICS, REPORTING_FORMS, YEAR_DAYS

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "xbrl"
MAX_BYTES = 200_000
YEARS = 3
# Fields xbrl.py reads; fy/fp/frame describe the filing, not the period, and
# are dropped to keep fixtures small.
KEEP_FIELDS = ("start", "end", "val", "accn", "form", "filed")


def _latest_fiscal_year_end(gaap: dict) -> date:
    ends = []
    for spec in METRICS.values():
        for concept in spec.concepts:
            for e in gaap.get(concept, {}).get("units", {}).get(spec.unit, []):
                if e.get("form") in ANNUAL_FORMS and e.get("start"):
                    start, end = date.fromisoformat(e["start"]), date.fromisoformat(e["end"])
                    if (end - start).days + 1 in YEAR_DAYS:
                        ends.append(end)
    if not ends:
        raise SystemExit("no fiscal-year figures found in this company's companyfacts")
    return max(ends)


def trim(document: dict, *, years: int = YEARS) -> dict:
    """Pure: full companyfacts -> the subset xbrl.py needs for the last
    `years` fiscal years (and the quarters after the latest one)."""
    gaap = document.get("facts", {}).get("us-gaap", {})
    latest = _latest_fiscal_year_end(gaap)
    cutoff = latest.replace(year=latest.year - years)
    kept: dict = {}
    for spec in METRICS.values():
        for concept in spec.concepts:
            entries = gaap.get(concept, {}).get("units", {}).get(spec.unit, [])
            rows = [
                {k: e[k] for k in KEEP_FIELDS if k in e}
                for e in entries
                if e.get("form") in REPORTING_FORMS and date.fromisoformat(e["end"]) > cutoff
            ]
            if rows:
                kept[concept] = {"units": {spec.unit: rows}}
    return {
        "cik": document.get("cik"),
        "entityName": document.get("entityName"),
        "facts": {"us-gaap": kept},
    }


def record(ticker: str) -> Path:
    settings = get_settings()
    client = EdgarClient(contact_email=settings.sec_contact_email, limiter=shared_edgar_limiter())
    connector = EdgarConnector(client, bronze_dir=settings.bronze_dir)
    cik, _ = connector.resolve(ticker)
    document = connector.company_facts(cik)
    if document is None:
        raise SystemExit(f"{ticker}: SEC has no companyfacts for CIK {cik}")
    fixture = {
        "_recorded": {
            "on": date.today().isoformat(),
            "source": COMPANY_FACTS_URL.format(cik=cik),
            "trimmed": f"METRICS concepts, 10-K/10-Q only, last {YEARS} fiscal years",
        },
        **trim(document),
    }
    text = json.dumps(fixture, separators=(",", ":"))
    if len(text) > MAX_BYTES:
        raise SystemExit(f"{ticker}: trimmed fixture is {len(text):,} bytes, over {MAX_BYTES:,}")
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    path = FIXTURE_DIR / f"{ticker.upper()}.json"
    path.write_text(text + "\n")
    return path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tickers", nargs="+")
    args = parser.parse_args(argv)
    for ticker in args.tickers:
        path = record(ticker)
        print(f"{ticker.upper()}: {path} ({path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    sys.exit(main())
