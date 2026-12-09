"""Companies: the home page — every tracked company as a card with its
headline numbers, straight from its SEC filings, beside a feed of the newest
filings across all of them."""

from __future__ import annotations

import html

import streamlit as st

from filingsage_ui import format as fmt
from filingsage_ui.api import ApiError
from filingsage_ui.components import (
    cached_latest_filings,
    cached_overview,
    masthead,
    show_api_error,
    signed_change_html,
)

PER_ROW = 2  # cards per row inside the left column; the feed takes the right


def _md(text: str) -> str:
    """Escape what Markdown would read as formatting, for a page_link label."""
    return "".join("\\" + ch if ch in "*_`[]$<>" else ch for ch in text)


masthead(
    "Research companies from what they file",
    "Financials, events and answers drawn only from SEC filings, with every number and "
    "claim traceable to its source. Pick a company to open its research page.",
    eyebrow="FilingSage",
)

try:
    with st.spinner("Loading companies…"):
        rows = cached_overview()
except ApiError as err:
    show_api_error(err)
    st.stop()

if not rows:
    st.info(
        "No companies tracked yet. Add one on the **Filings** page to start.",
        icon=":material/inbox:",
    )
    st.page_link("views/filings.py", label="Track a company", icon=":material/add:")
    st.stop()

# --- jump straight to a company --------------------------------------------------
labels = {fmt.company_label(r["ticker"], r["name"]): r["ticker"] for r in rows}
jump_col, sort_col = st.columns([2, 1.4])
jump = jump_col.selectbox(
    "Go to company", list(labels), index=None, placeholder="Go to company: type a ticker or name",
    label_visibility="collapsed", key="go_to_company",
)
order = sort_col.segmented_control(
    "Sort by", ["Revenue", "Growth", "Latest filing"], default="Revenue",
    label_visibility="collapsed",
)
if jump:
    st.session_state.pop("go_to_company", None)
    st.switch_page("views/company.py", query_params={"ticker": labels[jump]})

sort_keys = {
    "Revenue": lambda r: r["revenue_ttm"] or 0,
    "Growth": lambda r: r["revenue_growth_yoy"] if r["revenue_growth_yoy"] is not None else -9,
    "Latest filing": lambda r: r["latest_filed_at"] or "",
}
rows = sorted(rows, key=sort_keys.get(order or "Revenue"), reverse=True)

cards, feed = st.columns([2.3, 1], gap="large")

with cards:
    for start in range(0, len(rows), PER_ROW):
        cols = st.columns(PER_ROW, gap="medium")
        for col, r in zip(cols, rows[start : start + PER_ROW], strict=False):
            ticker = fmt.display_ticker(r["ticker"])
            with col.container(border=True, key=f"card-{ticker}"):
                # The whole header is the link, so the biggest target on the card
                # opens the company; in-app navigation keeps the session.
                st.page_link(
                    "views/company.py",
                    label=f"**{_md(ticker)}** {_md(fmt.display_name(r['name']))}",
                    query_params={"ticker": ticker}, width="stretch",
                )
                new = '<span class="fs-new">New filing</span>' if fmt.is_recent(r["latest_filed_at"]) else ""
                note = (
                    '<span class="fs-note" title="See Data notes on the Financials tab">Data note</span>'
                    if r.get("warnings") else ""
                )
                st.html(
                    f'<div class="fs-card-sector">{html.escape(r["sector"] or "Sector not yet loaded")}</div>'
                    f'<div class="fs-card-row"><div>'
                    f'<div class="fs-figure">{fmt.money(r["revenue_ttm"])}</div>'
                    f'<div class="fs-figure-label">Revenue, last 12 months</div></div>'
                    f'{fmt.sparkline_html(r.get("revenue_series") or [])}</div>'
                    f'<div style="margin:0.55rem 0 0.2rem 0">'
                    f'{signed_change_html(r["revenue_growth_yoy"], "vs a year ago")}</div>'
                    f'<div class="fs-meta">Net margin {fmt.pct(r["net_margin_ttm"])}, '
                    f'latest filing {fmt.format_date(r["latest_filed_at"])}{new}{note}</div>'
                )

with feed:
    st.subheader("Latest filings", anchor=False)
    try:
        latest = cached_latest_filings(10)
    except ApiError as err:
        show_api_error(err)
        latest = []
    for f in latest:
        st.html(
            f'<div class="fs-feed-item"><div class="d">{fmt.format_date(f["filed_at"])}</div>'
            f'<div class="e"><span class="t">{html.escape(fmt.display_ticker(f["ticker"]))}</span>'
            f'<span class="f">{html.escape(f["form_type"])}</span><br>'
            f'<a href="{html.escape(f["edgar_url"])}" target="_blank" rel="noopener">'
            f"{html.escape(fmt.feed_text(f))}</a></div></div>"
        )
    if not latest:
        st.caption("No filings yet. They appear here as they are found on EDGAR.")
    else:
        st.caption("Newest first, across every tracked company. Each opens on sec.gov.")

st.caption(
    "Figures come from the companies' XBRL financial data filed with the SEC. Revenue "
    "growth compares the latest quarter with the same quarter a year earlier. Bars show "
    "quarterly revenue, oldest to newest; lighter bars are derived fourth quarters."
)
