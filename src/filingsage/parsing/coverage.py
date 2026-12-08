"""How much of each 10-K/10-Q ends up under a section — `cli audit-coverage`.

Text that no section claims is never chunked, so it can't be retrieved or
cited, and nothing fails: the filing still reads as `embedded`. This measures
that gap from bronze with the pipeline's own parsing function.

Two percentages, because they answer different questions: `tracked` is text
under a named section (business, mdna, ...); `indexed` also counts text kept
under the "other" fallback — searchable, but not attributed to a section.
Neither is expected to reach 100%: cover pages, tables of contents, exhibit
lists and signatures are left out on purpose.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from filingsage.parsing.sections import OTHER_SECTION
from filingsage.parsing.silver import section_document

MIN_EXPECTED_CHARS = 500
EXPECTED_SECTIONS: dict[str, tuple[str, ...]] = {
    "10-K": ("business", "risk_factors", "mdna", "market_risk",
             "financial_statements", "legal_proceedings"),
    "10-Q": ("financial_statements", "mdna", "market_risk",
             "legal_proceedings", "risk_factors"),
}
_SHORT_NAMES = {
    "business": "business", "risk_factors": "risk", "mdna": "mdna",
    "market_risk": "market", "financial_statements": "statements",
    "legal_proceedings": "legal",
}


@dataclass(frozen=True, slots=True)
class FilingCoverage:
    ticker: str
    accession_no: str
    form_type: str
    filed_at: date
    doc_chars: int
    section_chars: dict[str, int]  # characters per section key

    @property
    def tracked_chars(self) -> int:
        return sum(n for key, n in self.section_chars.items() if key != OTHER_SECTION)

    @property
    def indexed_chars(self) -> int:
        return sum(self.section_chars.values())

    @property
    def tracked_pct(self) -> float:
        return _pct(self.tracked_chars, self.doc_chars)

    @property
    def indexed_pct(self) -> float:
        return _pct(self.indexed_chars, self.doc_chars)

    @property
    def missing(self) -> list[str]:
        return [s for s in EXPECTED_SECTIONS.get(self.form_type, ()) if s not in self.section_chars]

    @property
    def short(self) -> list[str]:
        return [
            s for s in EXPECTED_SECTIONS.get(self.form_type, ())
            if 0 < self.section_chars.get(s, 0) < MIN_EXPECTED_CHARS
        ]


def _pct(part: int, whole: int) -> float:
    return 100.0 * part / whole if whole else 0.0


def measure(
    html: str, *, ticker: str, company: str, accession_no: str, form_type: str, filed_at: date
) -> FilingCoverage:
    cleaned, sections = section_document(html, form_type, company)
    chars: dict[str, int] = {}
    for s in sections:
        chars[s.key] = chars.get(s.key, 0) + len(s.text)
    return FilingCoverage(
        ticker=ticker, accession_no=accession_no, form_type=form_type, filed_at=filed_at,
        doc_chars=len("\n".join(cleaned.lines)), section_chars=chars,
    )


def _problems(c: FilingCoverage) -> str:
    parts = []
    if c.missing:
        parts.append("missing " + ",".join(_SHORT_NAMES[s] for s in c.missing))
    if c.short:
        parts.append("short " + ",".join(_SHORT_NAMES[s] for s in c.short))
    return "; ".join(parts) or "-"


_HEADER = (f"{'ticker':6} {'form':5} {'filed':10} {'accession':20} {'doc chars':>10} "
           f"{'tracked':>10} {'tracked%':>8} {'indexed%':>8}  expected sections")


def _row(c: FilingCoverage) -> str:
    return (f"{c.ticker:6} {c.form_type:5} {c.filed_at.isoformat():10} {c.accession_no:20} "
            f"{c.doc_chars:>10,} {c.tracked_chars:>10,} {c.tracked_pct:>7.1f}% "
            f"{c.indexed_pct:>7.1f}%  {_problems(c)}")


def report(results: Iterable[FilingCoverage], *, worst: int = 15) -> str:
    rows = sorted(results, key=lambda c: (c.ticker, c.filed_at, c.accession_no))
    if not rows:
        return "No 10-K or 10-Q filings with a bronze file."
    out = [f"Every filing ({len(rows)}). 'short' = under {MIN_EXPECTED_CHARS} characters.",
           "", _HEADER, *(_row(c) for c in rows)]

    out += ["", "Per ticker (characters pooled across its filings)", "",
            f"{'ticker':6} {'filings':>7} {'doc chars':>12} {'tracked':>12} {'tracked%':>8} "
            f"{'indexed%':>8} {'with a section missing':>23}"]
    for ticker in sorted({c.ticker for c in rows}):
        mine = [c for c in rows if c.ticker == ticker]
        doc = sum(c.doc_chars for c in mine)
        tracked = sum(c.tracked_chars for c in mine)
        indexed = sum(c.indexed_chars for c in mine)
        out.append(f"{ticker:6} {len(mine):>7} {doc:>12,} {tracked:>12,} "
                   f"{_pct(tracked, doc):>7.1f}% {_pct(indexed, doc):>7.1f}% "
                   f"{sum(bool(c.missing) for c in mine):>23}")

    ranked = sorted(rows, key=lambda c: (c.indexed_pct, c.tracked_pct))[:worst]
    out += ["", f"Worst {len(ranked)} by indexed %", "", _HEADER, *(_row(c) for c in ranked)]
    return "\n".join(out)
