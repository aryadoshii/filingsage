"""Golden tests: extraction and data notes on REAL SEC companyfacts.

The fixtures (tests/fixtures/xbrl/, recorded with
scripts/record_xbrl_fixture.py on 2026-10-05) are trimmed copies of Apple's,
JPMorgan's and Alphabet's companyfacts. Every value asserted below was
checked by hand against the filing's own text on sec.gov — the accession
number of that filing is next to each one. A derived quarter is checked
against the two reported figures it comes from (full year from the 10-K
minus nine months from the Q3 10-Q), or, where the company reports that
quarter directly elsewhere, against that.

Values are USD; filings state them in millions.
"""

from __future__ import annotations

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

from filingsage.financials.quality import data_notes
from filingsage.financials.xbrl import METRICS, extract_facts

FIXTURES = Path(__file__).parent / "fixtures" / "xbrl"
M = 1_000_000


def _facts(ticker: str):
    return extract_facts(json.loads((FIXTURES / f"{ticker}.json").read_text()))


def _value(facts, metric: str, period: str, start: str, end: str) -> tuple[float, bool]:
    [f] = [f for f in facts if f.metric == metric and f.period == period
           and f.start == date.fromisoformat(start) and f.end == date.fromisoformat(end)]
    return f.value, f.derived


# --- Apple: fiscal year ends late September ----------------------------------


def test_apple_fiscal_2025():
    facts = _facts("AAPL")
    # 10-K 0000320193-25-000079: total net sales $416,161M, net income $112,010M.
    assert _value(facts, "revenue", "annual", "2024-09-29", "2025-09-27") == (416_161 * M, False)
    assert _value(facts, "net_income", "annual", "2024-09-29", "2025-09-27") == (112_010 * M, False)


def test_apple_q4_fiscal_2025_is_derived_from_the_10k_and_the_q3_10q():
    facts = _facts("AAPL")
    # 10-K 0000320193-25-000079 full year minus 10-Q 0000320193-25-000073
    # nine months ended June 28, 2025: net sales 416,161 - 313,695;
    # net income 112,010 - 84,544.
    assert _value(facts, "revenue", "quarter", "2025-06-29", "2025-09-27") == (102_466 * M, True)
    assert _value(facts, "net_income", "quarter", "2025-06-29", "2025-09-27") == (27_466 * M, True)


# --- JPMorgan: revenue is "total net revenue" ---------------------------------


def test_jpmorgan_fiscal_2025():
    facts = _facts("JPM")
    # 10-K 0001628280-26-008131: total net revenue $182,447M, net income $57,048M.
    assert _value(facts, "revenue", "annual", "2025-01-01", "2025-12-31") == (182_447 * M, False)
    assert _value(facts, "net_income", "annual", "2025-01-01", "2025-12-31") == (57_048 * M, False)


def test_jpmorgan_derived_q4_2025_matches_the_quarter_reported_in_a_later_10q():
    facts = _facts("JPM")
    # Derived as full year minus nine months; the Q2 2026 10-Q
    # (0001628280-26-054343) reports 4Q25 directly in its highlights table:
    # total net revenue $45,798M, net income $13,025M.
    assert _value(facts, "revenue", "quarter", "2025-10-01", "2025-12-31") == (45_798 * M, True)
    assert _value(facts, "net_income", "quarter", "2025-10-01", "2025-12-31") == (13_025 * M, True)


def test_jpmorgan_q2_2026_revenue_includes_the_visa_gain():
    facts = _facts("JPM")
    # 10-Q 0001628280-26-054343: total net revenue $57,347M vs $44,912M, including
    # a $4.6B net gain on Visa shares and $1.0B of equity-investment gains.
    assert _value(facts, "revenue", "quarter", "2026-04-01", "2026-06-30") == (57_347 * M, False)
    assert _value(facts, "revenue", "quarter", "2025-04-01", "2025-06-30") == (44_912 * M, False)


# --- Alphabet ----------------------------------------------------------------


def test_alphabet_fiscal_2025_and_derived_q4():
    facts = _facts("GOOGL")
    # 10-K 0001652044-26-000018: revenues $402,836M, net income $132,170M.
    assert _value(facts, "revenue", "annual", "2025-01-01", "2025-12-31") == (402_836 * M, False)
    assert _value(facts, "net_income", "annual", "2025-01-01", "2025-12-31") == (132_170 * M, False)
    # Minus nine months from 10-Q 0001652044-25-000091: 289,007 and 97,715.
    assert _value(facts, "revenue", "quarter", "2025-10-01", "2025-12-31") == (113_829 * M, True)
    assert _value(facts, "net_income", "quarter", "2025-10-01", "2025-12-31") == (34_455 * M, True)


def test_alphabet_q2_2026_net_margin_is_real_and_gets_one_data_note():
    facts = _facts("GOOGL")
    # 10-Q 0001652044-26-000071: revenues $119,796M, net income $112,193M —
    # other income $97,983M, mostly $99,031M of gains on equity securities.
    assert _value(facts, "revenue", "quarter", "2026-04-01", "2026-06-30") == (119_796 * M, False)
    assert _value(facts, "net_income", "quarter", "2026-04-01", "2026-06-30") == (112_193 * M, False)

    [note] = data_notes(facts)
    assert (note.severity, note.metric, note.period_end) == ("warning", "net_margin", date(2026, 6, 30))
    assert "93.7%" in note.message


@pytest.mark.parametrize("ticker", ["AAPL", "JPM"])
def test_real_filings_without_anomalies_produce_no_data_notes(ticker):
    assert data_notes(_facts(ticker)) == []


# --- the fixtures themselves ---------------------------------------------------


def _recorder():
    path = Path(__file__).resolve().parent.parent / "scripts" / "record_xbrl_fixture.py"
    spec = importlib.util.spec_from_file_location("record_xbrl_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("ticker", ["AAPL", "JPM", "GOOGL"])
def test_fixtures_are_small_and_hold_only_what_extraction_reads(ticker):
    path = FIXTURES / f"{ticker}.json"
    assert path.stat().st_size < 200_000
    concepts = set(json.loads(path.read_text())["facts"]["us-gaap"])
    assert concepts <= {c for spec in METRICS.values() for c in spec.concepts}


def test_trim_keeps_three_fiscal_years_of_reporting_forms_and_drops_the_rest():
    recorder = _recorder()
    entry = {"accn": "a", "filed": "2026-01-01", "fy": 2025, "fp": "FY", "frame": "CY2025"}
    document = {"cik": 1, "entityName": "X", "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [
            {**entry, "start": "2025-01-01", "end": "2025-12-31", "val": 4, "form": "10-K"},
            {**entry, "start": "2022-01-01", "end": "2022-12-31", "val": 1, "form": "10-K"},
            {**entry, "start": "2023-01-01", "end": "2023-12-31", "val": 2, "form": "10-K"},
            {**entry, "start": "2025-10-01", "end": "2025-12-31", "val": 9, "form": "8-K"},
        ]}},
        "SomethingElse": {"units": {"USD": [{**entry, "end": "2025-12-31", "val": 7, "form": "10-K"}]}},
    }}}

    trimmed = recorder.trim(document)

    rows = trimmed["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    assert sorted(r["val"] for r in rows) == [2, 4]       # 2022 is older than 3 fiscal years; 8-K dropped
    assert set(rows[0]) == {"start", "end", "val", "accn", "form", "filed"}  # fy/fp/frame dropped
    assert "SomethingElse" not in trimmed["facts"]["us-gaap"]
