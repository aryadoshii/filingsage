"""Text audit of a company's stored financial facts — `cli audit-financials`.

For every metric and period: the value, the XBRL concept it came from,
whether it was derived (e.g. Q4 = full year minus nine months), and the
accession number and filing date of its source — everything needed to check
a figure against the filing on sec.gov. Then the data notes from
financials/quality.py. Pure: rows in, text out, so tests cover it directly.

Values print in USD millions, the unit 10-Qs and 10-Ks use, so a line here
can be compared with the filing by eye.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from typing import Literal, Protocol

from filingsage.financials.quality import data_notes
from filingsage.financials.xbrl import METRICS

SAME_DATE = timedelta(days=7)  # balance-sheet dates vs fiscal-year ends (as report.py)


class AuditFact(Protocol):
    metric: str
    period: str
    start: date | None
    end: date
    value: float
    derived: bool
    concept: str
    accession_no: str | None
    filed: date | None


def _value(metric: str, value: float) -> str:
    if METRICS[metric].kind == "per_share":
        return f"{value:,.2f}"
    return f"{value / 1e6:,.1f}"


def _rows_for(facts: list[AuditFact], metric: str, period: str, limit: int,
              annual_ends: list[date]) -> list[AuditFact]:
    kind = METRICS[metric].kind
    if kind == "instant":
        series = sorted((f for f in facts if f.metric == metric and f.period == "instant"),
                        key=lambda f: f.end)
        if period == "annual":
            series = [f for f in series if any(abs(f.end - e) <= SAME_DATE for e in annual_ends)]
        return series[-limit:]
    return sorted((f for f in facts if f.metric == metric and f.period == period),
                  key=lambda f: f.end)[-limit:]


def audit_report(
    *, ticker: str, name: str, cik: int, facts: Iterable[AuditFact],
    period: Literal["quarter", "annual"] = "quarter", limit: int = 8,
) -> str:
    facts = list(facts)
    annual_ends = sorted({f.end for f in facts if f.period == "annual"})
    label = "quarterly" if period == "quarter" else "annual"
    out = [
        f"{ticker} — {name} (CIK {cik}) · {label}, latest {limit} periods",
        "USD millions (per-share figures in USD), as stored from SEC XBRL companyfacts.",
    ]
    if not facts:
        out.append("\nNo financial facts stored yet. Run: python -m filingsage.cli refresh-company "
                   f"{ticker}")
        return "\n".join(out)

    header = f"  {'period':23} {'value':>13}  {'derived':7}  {'concept':54} {'accession':21} filed"
    for metric, spec in METRICS.items():
        rows = _rows_for(facts, metric, period, limit, annual_ends)
        out.append(f"\n{metric}{' (balance sheet)' if spec.kind == 'instant' else ''}")
        if not rows:
            out.append("  (none)")
            continue
        out.append(header)
        for f in rows:
            span = f"{f.start}..{f.end}" if f.start else f"at {f.end}"
            out.append(
                f"  {span:23} {_value(metric, f.value):>13}  {'yes' if f.derived else '-':7}  "
                f"{f.concept:54} {f.accession_no or '-':21} {f.filed or '-'}"
            )

    notes = data_notes(facts)
    out.append(f"\nData notes ({len(notes)})")
    if not notes:
        out.append("  None: every check passed.")
    for n in notes:
        out.append(f"  {n.severity.upper():8} {n.metric} · {n.period_end}: {n.message}")
    return "\n".join(out)
