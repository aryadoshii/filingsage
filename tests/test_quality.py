"""Data-quality checks (financials/quality.py). Pure unit tests over small
hand-built fact lists, so every threshold is pinned exactly: one case just
inside each limit, one just outside."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from filingsage.financials import quality
from filingsage.financials.quality import DataNote, data_notes, warning_count


@dataclass(frozen=True)
class F:
    metric: str
    period: str
    start: date | None
    end: date
    value: float
    derived: bool = False
    concept: str = "Revenues"


# Calendar-year quarters: (start, end).
Q = {
    "2024Q4": (date(2024, 10, 1), date(2024, 12, 31)),
    "2025Q1": (date(2025, 1, 1), date(2025, 3, 31)),
    "2025Q2": (date(2025, 4, 1), date(2025, 6, 30)),
    "2025Q3": (date(2025, 7, 1), date(2025, 9, 30)),
    "2025Q4": (date(2025, 10, 1), date(2025, 12, 31)),
    "2026Q1": (date(2026, 1, 1), date(2026, 3, 31)),
}
FY2025 = (date(2025, 1, 1), date(2025, 12, 31))


def q(metric, name, value, **kw):
    start, end = Q[name]
    return F(metric, "quarter", start, end, value, **kw)


def year(metric, value, **kw):
    return F(metric, "annual", *FY2025, value, **kw)


def ytd(metric, end_q, value, **kw):
    return F(metric, "ytd", FY2025[0], Q[end_q][1], value, **kw)


def quarter_with(revenue, *, net=None, gross=None, op=None, name="2025Q1"):
    facts = [q("revenue", name, revenue)]
    for metric, v in (("net_income", net), ("gross_profit", gross), ("operating_income", op)):
        if v is not None:
            facts.append(q(metric, name, v, concept="X"))
    return facts


# --- margins ----------------------------------------------------------------


def test_net_margin_above_80_percent_is_flagged_with_period_and_line():
    [note] = quality.margin_notes(quarter_with(100, net=81))
    assert (note.severity, note.metric, note.period_end) == ("warning", "net_margin", date(2025, 3, 31))
    assert "81.0%" in note.message and "quarter ending 31 Mar 2025" in note.message


def test_net_margins_inside_the_range_are_fine():
    assert quality.margin_notes(quarter_with(100, net=80)) == []
    assert quality.margin_notes(quarter_with(100, net=-100)) == []


def test_net_loss_beyond_minus_100_percent_is_flagged():
    [note] = quality.margin_notes(quarter_with(100, net=-101))
    assert note.metric == "net_margin"


def test_gross_margin_above_100_percent_is_flagged():
    notes = quality.margin_notes(quarter_with(100, gross=101))
    assert [n.metric for n in notes] == ["gross_margin"]


def test_operating_margin_above_gross_margin_is_flagged():
    notes = quality.margin_notes(quarter_with(100, gross=40, op=41))
    assert [n.metric for n in notes] == ["operating_margin"]
    assert quality.margin_notes(quarter_with(100, gross=40, op=40)) == []


def test_annual_columns_are_checked_too():
    [note] = quality.margin_notes([year("revenue", 100), year("net_income", 90, concept="X")])
    assert "fiscal year ending 31 Dec 2025" in note.message


# --- derived quarters -------------------------------------------------------


def test_a_negative_derived_quarter_is_flagged():
    facts = [q("revenue", "2025Q3", 100), q("revenue", "2025Q4", -5, derived=True)]
    [note] = quality.derived_quarter_notes(facts)
    assert note.period_end == date(2025, 12, 31) and "negative" in note.message
    assert "check the Q4 derivation" in note.message


def test_a_derived_quarter_far_from_its_neighbours_is_flagged():
    facts = [q("revenue", "2025Q3", 100), q("revenue", "2025Q4", 161, derived=True),
             q("revenue", "2026Q1", 100)]
    [note] = quality.derived_quarter_notes(facts)
    assert "61.0% away" in note.message


def test_a_derived_quarter_within_60_percent_of_its_neighbours_is_fine():
    facts = [q("revenue", "2025Q3", 100), q("revenue", "2025Q4", 159, derived=True),
             q("revenue", "2026Q1", 100)]
    assert quality.derived_quarter_notes(facts) == []


def test_reported_quarters_are_never_judged_as_derived_outliers():
    facts = [q("revenue", "2025Q3", 100), q("revenue", "2025Q4", 900), q("revenue", "2026Q1", 100)]
    assert quality.derived_quarter_notes(facts) == []


# --- reported quarters vs year-to-date --------------------------------------


def test_quarters_that_dont_add_up_to_the_reported_ytd_are_flagged():
    facts = [q("revenue", "2025Q1", 100), q("revenue", "2025Q2", 100), q("revenue", "2025Q3", 100),
             ytd("revenue", "2025Q3", 304)]
    [note] = quality.ytd_sum_notes(facts)
    assert note.period_end == date(2025, 9, 30)
    assert "9-month total" in note.message and "different XBRL tags" in note.message


def test_quarters_within_1_percent_of_the_ytd_are_fine():
    facts = [q("revenue", "2025Q1", 100), q("revenue", "2025Q2", 100), ytd("revenue", "2025Q2", 201.9)]
    assert quality.ytd_sum_notes(facts) == []


def test_a_ytd_is_only_compared_when_reported_quarters_cover_it_exactly():
    """Q2 is derived here (from the YTD itself), so comparing would be circular."""
    facts = [q("revenue", "2025Q1", 100), q("revenue", "2025Q2", 150, derived=True),
             ytd("revenue", "2025Q2", 250)]
    assert quality.ytd_sum_notes(facts) == []


# --- tag changes ------------------------------------------------------------


def test_a_tag_switch_within_the_window_is_an_info_note():
    facts = [q("revenue", "2025Q1", 100, concept="SalesRevenueNet"),
             q("revenue", "2025Q2", 100, concept="Revenues")]
    [note] = quality.concept_change_notes(facts)
    assert (note.severity, note.period_end) == ("info", date(2025, 6, 30))
    assert "Revenues" in note.message and "SalesRevenueNet" in note.message


def test_a_tag_switch_older_than_eight_quarters_is_ignored():
    start = date(2023, 1, 1)
    facts = []
    for i in range(10):
        s = start + timedelta(days=91 * i)
        facts.append(F("revenue", "quarter", s, s + timedelta(days=90), 100,
                       concept="Old" if i == 0 else "New"))
    assert quality.concept_change_notes(facts) == []


# --- TTM vs annual ----------------------------------------------------------


def _four_quarters(values, **kw):
    return [q("revenue", n, v, **kw) for n, v in zip(("2025Q1", "2025Q2", "2025Q3", "2025Q4"), values,
                                                     strict=True)]


def test_four_quarters_that_dont_match_the_annual_report_are_flagged():
    facts = [*_four_quarters([100, 100, 100, 100]), year("revenue", 410)]
    [note] = quality.ttm_vs_annual_notes(facts)
    assert note.period_end == date(2025, 12, 31) and "annual report says" in note.message


def test_four_quarters_matching_the_annual_within_1_percent_are_fine():
    facts = [*_four_quarters([100, 100, 100, 100]), year("revenue", 403.9)]
    assert quality.ttm_vs_annual_notes(facts) == []


def test_ttm_is_not_compared_when_the_quarters_dont_cover_the_year():
    facts = [*_four_quarters([100, 100, 100, 100])[1:], year("revenue", 900)]
    assert quality.ttm_vs_annual_notes(facts) == []


# --- all together -----------------------------------------------------------


def test_notes_are_sorted_warnings_first_and_counted():
    facts = [
        q("revenue", "2025Q1", 100, concept="Old"),
        q("revenue", "2025Q2", 100, concept="New"),
        q("net_income", "2025Q1", 90, concept="NetIncomeLoss"),
    ]
    notes = data_notes(facts)
    assert [n.severity for n in notes] == ["warning", "info"]
    assert warning_count(notes) == 1
    assert all(isinstance(n, DataNote) for n in notes)


def test_clean_data_produces_no_notes():
    facts = [*_four_quarters([100, 110, 120, 130]), year("revenue", 460),
             *[q("net_income", n, 20, concept="NetIncomeLoss") for n in ("2025Q1", "2025Q2")]]
    assert data_notes(facts) == []


# --- overview snapshot (financials/overview.py) ----------------------------


def test_a_company_without_facts_gets_an_empty_but_valid_snapshot():
    import json

    from filingsage.financials.overview import overview_snapshot

    snapshot = overview_snapshot([])
    assert snapshot == {"revenue_ttm": None, "revenue_growth_yoy": None, "net_margin_ttm": None,
                        "as_of": None, "revenue_series": [], "warnings": 0}
    json.dumps(snapshot)  # stored as JSONB: must serialise as-is
