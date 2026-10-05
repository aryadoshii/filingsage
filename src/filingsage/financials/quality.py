"""Automatic data-quality checks on a company's stored financial facts.

Pure functions, no I/O (same convention as report.py): stored facts in, a
list of DataNote out. A note is not a correction — the numbers stay exactly
as the SEC data has them. It tells a reader where a figure deserves a second
look and why: either the company's results really are unusual (a large
one-off gain), or something in the XBRL data or our derivation of it is off
(a tag that covers a different scope, a Q4 computed from mismatched inputs).
The message says which period and which line, in plain language.

Checks run over the periods the dashboard shows (the latest
RECENT_QUARTERS quarters and RECENT_YEARS fiscal years), so the notes match
what's on screen rather than flagging something from a decade ago.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal, Protocol

from filingsage.financials.report import statement

RECENT_QUARTERS = 8
RECENT_YEARS = 5
NET_MARGIN_RANGE = (-1.0, 0.8)
DERIVED_OUTLIER = 0.6        # a derived quarter this far from its neighbours' average
SUM_TOLERANCE = 0.01         # quarters vs YTD, and TTM vs annual
SAME_DAY = timedelta(days=3)  # period boundaries: 52/53-week calendars drift by days

Severity = Literal["warning", "info"]

LINE_NAMES = {
    "revenue": "revenue",
    "gross_profit": "gross profit",
    "operating_income": "operating income",
    "net_income": "net income",
    "operating_cash_flow": "operating cash flow",
    "capex": "capital expenditures",
    "gross_margin": "gross margin",
    "operating_margin": "operating margin",
    "net_margin": "net margin",
}


class StoredFact(Protocol):
    metric: str
    period: str
    start: date | None
    end: date
    value: float
    derived: bool
    concept: str


@dataclass(frozen=True, slots=True)
class DataNote:
    severity: Severity
    metric: str
    period_end: date | None
    message: str


def _day(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _money(x: float) -> str:
    sign = "-" if x < 0 else ""
    x = abs(x)
    for threshold, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if x >= threshold:
            return f"{sign}${x / threshold:,.1f}{suffix}"
    return f"{sign}${x:,.0f}"


def _period(kind: str, end: date) -> str:
    return f"the {'quarter' if kind == 'quarter' else 'fiscal year'} ending {_day(end)}"


def _same_day(a: date, b: date) -> bool:
    return abs(a - b) <= SAME_DAY


def _series(facts: list[StoredFact], metric: str, period: str) -> list[StoredFact]:
    return sorted((f for f in facts if f.metric == metric and f.period == period), key=lambda f: f.end)


# --- margins ----------------------------------------------------------------


def margin_notes(facts: Iterable[StoredFact]) -> list[DataNote]:
    facts = list(facts)
    notes = []
    for kind, limit in (("quarter", RECENT_QUARTERS), ("annual", RECENT_YEARS)):
        for col in statement(facts, period=kind, limit=limit):
            v, where = col.values, _period(kind, col.end)
            net, gross, op = v.get("net_margin"), v.get("gross_margin"), v.get("operating_margin")
            lo, hi = NET_MARGIN_RANGE
            if net is not None and not lo <= net <= hi:
                notes.append(DataNote("warning", "net_margin", col.end, (
                    f"Net margin was {_pct(net)} for {where}, outside the usual "
                    f"{_pct(lo)} to {_pct(hi)} range. Usually a one-off item below operating "
                    "income (such as a gain or loss on investments) rather than a data error: "
                    "check the income statement in that filing before comparing periods."
                )))
            if gross is not None and gross > 1.0:
                notes.append(DataNote("warning", "gross_margin", col.end, (
                    f"Gross margin was {_pct(gross)} for {where}: gross profit is larger than "
                    "revenue, which usually means the two figures come from XBRL tags that "
                    "cover different things."
                )))
            if gross is not None and op is not None and op > gross:
                notes.append(DataNote("warning", "operating_margin", col.end, (
                    f"Operating margin ({_pct(op)}) is above gross margin ({_pct(gross)}) for "
                    f"{where}. Operating income normally can't exceed gross profit, so one of "
                    "the two tags probably covers a different scope."
                )))
    return notes


# --- derived quarters -------------------------------------------------------


def derived_quarter_notes(facts: Iterable[StoredFact], metric: str = "revenue") -> list[DataNote]:
    quarters = _series(list(facts), metric, "quarter")
    recent = quarters[-RECENT_QUARTERS:]
    offset = len(quarters) - len(recent)
    line = LINE_NAMES.get(metric, metric)
    notes = []
    for i, q in enumerate(recent, start=offset):
        if not q.derived:
            continue
        where = _period("quarter", q.end)
        if q.value < 0:
            notes.append(DataNote("warning", metric, q.end, (
                f"Derived {line} for {where} is negative ({_money(q.value)}). Companies "
                "report the fourth quarter only inside the annual figure, so this quarter was "
                "computed as full year minus nine months: check the Q4 derivation."
            )))
            continue
        neighbours = [quarters[j].value for j in (i - 1, i + 1) if 0 <= j < len(quarters)]
        if not neighbours:
            continue
        average = sum(neighbours) / len(neighbours)
        if average and abs(q.value - average) / abs(average) > DERIVED_OUTLIER:
            notes.append(DataNote("warning", metric, q.end, (
                f"Derived {line} for {where} ({_money(q.value)}) is "
                f"{_pct(abs(q.value - average) / abs(average))} away from the average of the "
                f"neighbouring quarters ({_money(average)}). It was computed as full year minus "
                "nine months: check the Q4 derivation."
            )))
    return notes


# --- reported quarters vs reported year-to-date -----------------------------


def _tiling(quarters: list[StoredFact], start: date, end: date) -> list[StoredFact] | None:
    """The reported quarters that exactly cover start..end, back to back, or None."""
    inside = [q for q in quarters if q.start and q.start >= start - SAME_DAY and q.end <= end + SAME_DAY]
    if not inside or not _same_day(inside[0].start, start) or not _same_day(inside[-1].end, end):
        return None
    for prev, cur in zip(inside, inside[1:], strict=False):
        if not _same_day(cur.start, prev.end + timedelta(days=1)):
            return None
    return inside


def ytd_sum_notes(facts: Iterable[StoredFact]) -> list[DataNote]:
    facts = list(facts)
    notes = []
    for metric in ("revenue", "net_income", "operating_income", "gross_profit"):
        reported = [q for q in _series(facts, metric, "quarter") if not q.derived]
        recent_ends = [q.end for q in _series(facts, metric, "quarter")[-RECENT_QUARTERS:]]
        if not recent_ends:
            continue
        for ytd in _series(facts, metric, "ytd"):
            if ytd.end < recent_ends[0] or ytd.start is None:
                continue
            tiles = _tiling(reported, ytd.start, ytd.end)
            if tiles is None or not ytd.value:
                continue
            total = sum(q.value for q in tiles)
            gap = abs(total - ytd.value) / abs(ytd.value)
            if gap > SUM_TOLERANCE:
                months = round(((ytd.end - ytd.start).days + 1) / 30.4)
                notes.append(DataNote("warning", metric, ytd.end, (
                    f"Reported quarters of {LINE_NAMES[metric]} add up to {_money(total)}, but "
                    f"the reported {months}-month total to {_day(ytd.end)} is "
                    f"{_money(ytd.value)} (a {_pct(gap)} gap). The quarters and the year-to-date "
                    "figure probably come from different XBRL tags."
                )))
    return notes


# --- tag changes ------------------------------------------------------------


def concept_change_notes(facts: Iterable[StoredFact]) -> list[DataNote]:
    facts = list(facts)
    notes = []
    for metric in ("revenue", "gross_profit", "operating_income", "net_income"):
        recent = _series(facts, metric, "quarter")[-RECENT_QUARTERS:]
        for prev, cur in zip(recent, recent[1:], strict=False):
            if cur.concept != prev.concept:
                notes.append(DataNote("info", metric, cur.end, (
                    f"{LINE_NAMES[metric].capitalize()} is taken from the XBRL tag "
                    f"{cur.concept} from {_period('quarter', cur.end)}; the quarter before "
                    f"uses {prev.concept}. Figures either side of the switch may not be "
                    "strictly comparable."
                )))
    return notes


# --- trailing twelve months vs the annual report ----------------------------


def ttm_vs_annual_notes(facts: Iterable[StoredFact]) -> list[DataNote]:
    """The latest fiscal year against the four quarters that make it up —
    the trailing-twelve-month sum as of that year's end, i.e. the TTM that
    covers the same 12 months as the latest annual figure."""
    facts = list(facts)
    notes = []
    for metric in ("revenue", "net_income"):
        annuals = _series(facts, metric, "annual")
        if not annuals or annuals[-1].start is None or not annuals[-1].value:
            continue
        year = annuals[-1]
        tiles = _tiling(_series(facts, metric, "quarter"), year.start, year.end)
        if tiles is None or len(tiles) != 4:
            continue
        total = sum(q.value for q in tiles)
        gap = abs(total - year.value) / abs(year.value)
        if gap > SUM_TOLERANCE:
            notes.append(DataNote("warning", metric, year.end, (
                f"The four quarters of {_period('annual', year.end)} add up to {_money(total)} "
                f"of {LINE_NAMES[metric]}, but the annual report says {_money(year.value)} "
                f"(a {_pct(gap)} gap): the trailing-twelve-month figures won't match the "
                "annual report."
            )))
    return notes


def data_notes(facts: Iterable[StoredFact]) -> list[DataNote]:
    """Every check, warnings first, newest period first within each."""
    facts = list(facts)
    notes = [
        *margin_notes(facts),
        *derived_quarter_notes(facts),
        *ytd_sum_notes(facts),
        *concept_change_notes(facts),
        *ttm_vs_annual_notes(facts),
    ]
    return sorted(notes, key=lambda n: (n.severity != "warning", -(n.period_end or date.min).toordinal()))


def warning_count(notes: Iterable[DataNote]) -> int:
    return sum(n.severity == "warning" for n in notes)
