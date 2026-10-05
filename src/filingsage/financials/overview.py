"""The overview snapshot: one company's headline numbers, precomputed.

The companies overview (GET /overview) shows every tracked company's
trailing revenue, growth, net margin, a revenue sparkline and its data-note
count. Computing that on every request meant loading every financial fact
of every company. Instead refresh_company computes this snapshot from the
facts it has just extracted and stores it on the company row (JSONB), in
the same transaction as the facts — so the snapshot can never describe a
different set of facts than the ones stored.

Pure and JSON-ready: dates as ISO strings, floats as floats.
"""

from __future__ import annotations

from collections.abc import Iterable

from filingsage.financials.quality import StoredFact, data_notes, warning_count
from filingsage.financials.report import key_stats

SERIES_QUARTERS = 8


def overview_snapshot(facts: Iterable[StoredFact]) -> dict:
    facts = list(facts)
    stats = {s.key: s for s in key_stats(facts)}
    quarters = sorted(
        (f for f in facts if f.metric == "revenue" and f.period == "quarter"), key=lambda f: f.end
    )[-SERIES_QUARTERS:]
    as_of = stats["revenue_ttm"].as_of
    return {
        "revenue_ttm": stats["revenue_ttm"].value,
        "revenue_growth_yoy": stats["revenue_growth_yoy"].value,
        "net_margin_ttm": stats["net_margin_ttm"].value,
        "as_of": as_of.isoformat() if as_of else None,
        "revenue_series": [
            {"end": q.end.isoformat(), "value": q.value, "derived": q.derived} for q in quarters
        ],
        "warnings": warning_count(data_notes(facts)),
    }
