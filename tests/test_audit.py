"""audit-financials' report text (financials/audit.py) — unit tests over
hand-built facts. The CLI command itself is exercised end to end against
Postgres in test_company_pages.py."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from filingsage.financials.audit import audit_report


@dataclass(frozen=True)
class F:
    metric: str
    period: str
    start: date | None
    end: date
    value: float
    derived: bool = False
    concept: str = "Revenues"
    accession_no: str | None = "0001652044-26-000071"
    filed: date | None = date(2026, 7, 23)


FACTS = [
    F("revenue", "quarter", date(2026, 4, 1), date(2026, 6, 30), 119_796e6),
    F("net_income", "quarter", date(2026, 4, 1), date(2026, 6, 30), 112_193e6, concept="NetIncomeLoss"),
    F("revenue", "quarter", date(2025, 10, 1), date(2025, 12, 31), 113_829e6, derived=True,
      accession_no="0001652044-26-000018", filed=date(2026, 2, 5)),
    F("eps_diluted", "quarter", date(2026, 4, 1), date(2026, 6, 30), 9.21,
      concept="EarningsPerShareDiluted"),
    F("cash", "instant", None, date(2026, 6, 30), 21_000e6,
      concept="CashAndCashEquivalentsAtCarryingValue"),
    F("revenue", "annual", date(2025, 1, 1), date(2025, 12, 31), 402_836e6,
      accession_no="0001652044-26-000018", filed=date(2026, 2, 5)),
]


def _report(**kw):
    return audit_report(ticker="GOOGL", name="Alphabet Inc.", cik=1652044, facts=FACTS, **kw)


def test_each_figure_shows_value_concept_derived_flag_and_source():
    text = _report()
    line = next(ln for ln in text.splitlines() if "2026-04-01..2026-06-30" in ln and "119,796.0" in ln)
    assert "Revenues" in line and "0001652044-26-000071" in line and "2026-07-23" in line
    q4 = next(ln for ln in text.splitlines() if "113,829.0" in ln)
    assert " yes " in q4 and "0001652044-26-000018" in q4


def test_per_share_values_print_in_dollars_and_balance_sheet_is_labelled():
    text = _report()
    assert any("9.21" in ln and "EarningsPerShareDiluted" in ln for ln in text.splitlines())
    assert "cash (balance sheet)" in text and "at 2026-06-30" in text


def test_annual_view_lists_fiscal_years_only():
    text = _report(period="annual")
    assert "402,836.0" in text
    assert "119,796.0" not in text  # quarters belong to the quarterly view


def test_data_notes_follow_the_figures():
    text = _report()
    notes = text.split("Data notes", 1)[1]
    assert notes.startswith(" (1)")
    assert "WARNING" in notes and "net_margin · 2026-06-30" in notes and "93.7%" in notes


def test_a_company_without_facts_says_how_to_load_them():
    text = audit_report(ticker="NEWCO", name="New Co", cik=1, facts=[])
    assert "refresh-company NEWCO" in text
