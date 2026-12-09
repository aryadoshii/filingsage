"""Pure display helpers — no Streamlit, no network, so tests can cover them
directly. Everything a user reads is named here in plain language, not in
the pipeline's internal vocabulary."""

from __future__ import annotations

import html
import re
from datetime import UTC, date, datetime

from filingsage_ui.examples import FOLLOW_UP_DEFAULT, FOLLOW_UP_TEMPLATES

# Parser section keys (parsing/sections.py) -> what a reader calls them.
# Shown instead of an answer when no language model replied (the API's
# answer_status). The UI is its own image and can't import the API's text; a
# test keeps the two equal.
MODEL_UNAVAILABLE_MESSAGE = (
    "The answer service is busy right now. Your question was not lost; try again in a minute."
)


def model_unavailable(answer: dict) -> bool:
    """Did no language model reply? Distinct from "the filings don't cover it",
    which has its own message. An older API without answer_status gives False."""
    return answer.get("answer_status") == "model_unavailable"


SECTION_LABELS: dict[str, str] = {
    "business": "Business",
    "risk_factors": "Risk factors",
    "properties": "Properties",
    "legal_proceedings": "Legal proceedings",
    "mdna": "Management's discussion (MD&A)",
    "market_risk": "Market risk",
    "financial_statements": "Financial statements",
    "controls_and_procedures": "Controls and procedures",
    "material_agreement": "Material agreement",
    "results_of_operations": "Results of operations",
    "officer_changes": "Officer and director changes",
    "shareholder_votes": "Shareholder votes",
    "regulation_fd": "Reg FD disclosure",
    "other_events": "Other events",
    "financial_statements_exhibits": "Financial statements and exhibits",
    # An 8-K's exhibit rather than one of its Items (decision #44).
    "press_release": "Earnings press release (Exhibit 99.1)",
    # Text the filer didn't put under any Item heading (decision #42). Said
    # plainly, so a citation to it doesn't claim to know which part it is.
    "other": "Unsectioned filing text",
}

# Pipeline status -> (label a user understands, tone). Tone picks a reserved
# status color in the UI and always ships with the label, never color alone.
STATUS_LABELS: dict[str, tuple[str, str]] = {
    "discovered": ("Queued", "pending"),
    "fetched": ("Downloaded", "pending"),
    "parsed": ("Parsed", "pending"),
    "embedded": ("Searchable", "good"),
    "quarantined": ("Couldn't parse", "bad"),
}

IN_PROGRESS_STATUSES = ("discovered", "fetched", "parsed")

FORM_DESCRIPTIONS: dict[str, str] = {
    "10-K": "Annual report",
    "10-Q": "Quarterly report",
    "8-K": "Current report",
}

TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def section_label(key: str) -> str:
    if key in SECTION_LABELS:
        return SECTION_LABELS[key]
    match = re.fullmatch(r"item_(.+)", key)
    if match:
        return f"Item {match.group(1).upper()}"
    return key.replace("_", " ").capitalize()


def status_label(status: str) -> tuple[str, str]:
    return STATUS_LABELS.get(status, (status.capitalize(), "pending"))


def format_date(value: str | date | None) -> str:
    """'2025-10-31' -> '31 Oct 2025'. Unambiguous across locales."""
    if value is None:
        return "—"
    d = date.fromisoformat(value) if isinstance(value, str) else value
    return f"{d.day} {d.strftime('%b %Y')}"


def relative_time(value: str | datetime | None, *, now: datetime | None = None) -> str:
    if value is None:
        return "never"
    ts = datetime.fromisoformat(value) if isinstance(value, str) else value
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    seconds = int(((now or datetime.now(UTC)) - ts).total_seconds())
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        hours = seconds // 3600
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = seconds // 86400
    return f"{days} day{'s' if days != 1 else ''} ago"


def normalize_ticker(raw: str) -> str | None:
    """Upper-cased ticker if it looks like one, else None. EDGAR itself is
    the real validator (an unknown ticker fails at discovery); this only
    stops obvious typos before a request is sent."""
    ticker = raw.strip().upper()
    return ticker if TICKER_RE.fullmatch(ticker) else None


def citation_numbers(claims: list[dict]) -> dict[int, int]:
    """Number each cited chunk once, in order of first appearance across the
    claims — so the same source keeps the same [n] everywhere it's cited."""
    numbers: dict[int, int] = {}
    for claim in claims:
        for chunk_id in claim.get("chunk_ids", []):
            if chunk_id not in numbers:
                numbers[chunk_id] = len(numbers) + 1
    return numbers


def source_title(citation: dict) -> str:
    form = citation["form_type"]
    return (
        f"{citation['ticker']} {form} filed {format_date(citation['filed_at'])}, "
        f"{section_label(citation['section'])}"
    )


def excerpt_html(text: str, *, max_chars: int = 900) -> str:
    """Escape a filing excerpt for safe HTML display, trimming at a word
    boundary. Filing text is untrusted input — it is never rendered as
    markup."""
    text = " ".join(text.split())
    if len(text) > max_chars:
        cut = text.rfind(" ", 0, max_chars)
        text = text[: cut if cut > 0 else max_chars] + " …"
    return html.escape(text)


def coverage_fraction(embedded: int, total: int) -> float:
    return embedded / total if total else 0.0


EVENT_LABELS: dict[str, str] = {
    "filing.discovered": "Found on EDGAR",
    "filing.fetched": "Downloaded",
    "filing.parsed": "Split into sections",
    "filing.embedded": "Made searchable",
    "filing.parse_failed": "Couldn't parse",
    "filing.requeued": "Retried",
    "filing.recovery_reset": "Restarted from download",
    "company.refreshed": "Financials refreshed",
    "company.refresh_failed": "Financials refresh failed",
    "ingest.completed": "Checked EDGAR",
    "ingest.failed": "Couldn't check EDGAR",
    "pipeline.reconciled": "Checked for stuck filings",
    # filing.failed is labelled from its payload: "Failed at <step>".
}

# The pipeline step a failure event names -> the word a reader uses for it.
STEP_LABELS: dict[str, str] = {
    "fetch": "download",
    "parse": "parsing",
    "embed": "indexing",
    "refresh": "financials refresh",
    "ingest": "EDGAR check",
}

# Why the reconciler restarted a filing, in place of storage-layer jargon.
RESET_REASONS: dict[str, str] = {
    "bronze missing on disk": "Downloaded file was missing, so it's being downloaded again",
    "silver missing on disk": "Parsed file was missing, so it's being processed again",
}

# Event entity ids that aren't a filing or a ticker.
EVENT_SUBJECTS: dict[str, str] = {
    "watchlist": "All tracked companies",
    "pipeline": "All filings",
}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def event_label(event_type: str, payload: dict | None = None) -> str:
    """What happened, in plain words. Never the raw event type: an event
    this table doesn't know yet still reads as words ("analysis.completed"
    -> "Analysis completed")."""
    if event_type == "filing.failed":
        step = (payload or {}).get("step", "")
        return f"Failed at {STEP_LABELS.get(step, step.replace('_', ' ') or 'an unknown step')}"
    if event_type in EVENT_LABELS:
        return EVENT_LABELS[event_type]
    return event_type.replace(".", " ").replace("_", " ").capitalize()


def event_subject(event: dict) -> str:
    entity = event.get("entity_id", "")
    return EVENT_SUBJECTS.get(entity, entity)


def event_detail(event: dict) -> str:
    payload = event.get("payload") or {}
    kind = event.get("type", "")
    if kind in ("filing.failed", "company.refresh_failed", "ingest.failed"):
        attempts = payload.get("attempts")
        tries = f" (after {_plural(attempts, 'attempt')})" if attempts and attempts > 1 else ""
        return f"{payload.get('error', 'Unknown error')}{tries}"
    if kind == "company.refreshed":
        return _plural(payload.get("facts", 0), "financial fact")
    if kind == "ingest.completed":
        return _plural(payload.get("inserted", 0), "new filing")
    if kind == "filing.requeued":
        return f"Was stuck at: {status_label(payload.get('from_status', ''))[0]}"
    if kind == "filing.recovery_reset":
        reason = payload.get("reason", "")
        return RESET_REASONS.get(reason, reason)
    if kind == "pipeline.reconciled":
        retried = payload.get("requeued", 0)
        text = f"{_plural(retried, 'stuck filing')} retried" if retried else "Nothing stuck"
        attention = payload.get("needs_attention", 0)
        return text + (f"; {attention} need attention" if attention else "")
    if "chunk_count" in payload:
        n = payload["chunk_count"]
        return f"{n} passage{'s' if n != 1 else ''} indexed"
    if "section_count" in payload:
        n = payload["section_count"]
        return f"{n} section{'s' if n != 1 else ''}"
    if "reason" in payload:
        return str(payload["reason"])
    if "ticker" in payload:
        form = payload.get("form_type")
        return f"{payload['ticker']} {form}" if form else payload["ticker"]
    return ""


# --- data notes (financials/quality.py, via the API) ---------------------------

# The financial line a data note is about, as the statement table names it.
NOTE_LINES: dict[str, str] = {
    "revenue": "Revenue",
    "gross_profit": "Gross profit",
    "operating_income": "Operating income",
    "net_income": "Net income",
    "gross_margin": "Gross margin",
    "operating_margin": "Operating margin",
    "net_margin": "Net margin",
}


def sorted_notes(notes: list[dict]) -> list[dict]:
    """Warnings before info notes; newest period first within each (two
    stable sorts: by date, then by severity)."""
    newest_first = sorted(notes, key=lambda n: n.get("period_end") or "", reverse=True)
    return sorted(newest_first, key=lambda n: n.get("severity") != "warning")


def note_title(note: dict) -> str:
    """'Net margin · period ending 30 Jun 2026' — which line, which period."""
    metric = note.get("metric", "")
    line = NOTE_LINES.get(metric, metric.replace("_", " ").capitalize())
    end = note.get("period_end")
    return f"{line} · period ending {format_date(end)}" if end else line


def data_notes_label(notes: list[dict]) -> str:
    warnings = sum(n.get("severity") == "warning" for n in notes)
    infos = len(notes) - warnings
    parts = [f"{warnings} warning{'s' if warnings != 1 else ''}"] if warnings else []
    if infos:
        parts.append(f"{infos} note{'s' if infos != 1 else ''}")
    return "Data notes · " + ", ".join(parts) if parts else "Data notes"


def data_note_html(note: dict) -> str:
    """One note as escaped HTML. Not markdown: messages contain dollar
    amounts, and Streamlit's markdown renders a pair of $ signs as math."""
    warning = note.get("severity") == "warning"
    tag = "Warning" if warning else "Note"
    return (
        f'<div class="fs-datanote {"warn" if warning else "info"}">'
        f'<span class="tag">{tag}</span> <strong>{html.escape(note_title(note))}</strong>'
        f'<div class="msg">{html.escape(note.get("message", ""))}</div></div>'
    )


def searched_label(answer: dict) -> str:
    """What a /qa answer was drawn from, e.g. "Searched AMZN filings from the
    last 6 months, the company named in your question"."""
    ticker = answer.get("scope_ticker")
    filings = f"{ticker} filings" if ticker else "all companies' filings"
    recency, since = answer.get("scope_recency"), answer.get("scope_since")
    if recency == "recent":
        text = f"Searched {filings} from the last 6 months"
    elif recency == "expanded":
        text = f"Searched {filings} of any date: nothing matched in the last 6 months"
    elif since:
        text = f"Searched {filings} filed since {format_date(since)}"
    else:
        text = f"Searched {filings}"
    if ticker and answer.get("scope_source") == "question":
        text += " (company named in your question)"
    return text


# /readyz keys -> display names, in the order the dashboard shows them.
DEPENDENCY_LABELS: dict[str, str] = {"postgres": "Postgres", "redis": "Redis", "qdrant": "Qdrant"}


def dependency_status(readiness: dict) -> list[tuple[str, bool]]:
    """(name, is_ok) per dependency, from /readyz's body. A dependency the
    API didn't report counts as down rather than silently missing."""
    return [(label, readiness.get(key) == "ok") for key, label in DEPENDENCY_LABELS.items()]


# --- numbers -------------------------------------------------------------------

MINUS = "−"  # a real minus sign, not a hyphen: aligns with digits


def money(value: float | None, *, decimals: int = 1) -> str:
    """$391.0B / $512.3M / $12,345 — the scale a finance reader expects."""
    if value is None:
        return "—"
    sign = MINUS if value < 0 else ""
    v = abs(value)
    for threshold, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if v >= threshold:
            return f"{sign}${v / threshold:,.{decimals}f}{suffix}"
    return f"{sign}${v:,.0f}"


def pct(value: float | None, *, signed: bool = False, decimals: int = 1) -> str:
    if value is None:
        return "—"
    text = f"{abs(value) * 100:.{decimals}f}%"
    if value < 0:
        return MINUS + text
    return ("+" + text) if signed and value > 0 else text


def per_share(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{MINUS if value < 0 else ''}${abs(value):,.2f}"


FORMATTERS = {"money": money, "pct": pct, "eps": per_share}


def period_label(end: str, period: str) -> str:
    """Column header for a statement period: 'Sep 2025' or 'FY Sep 2025'.
    Calendar labels on purpose: fiscal quarter names differ by company
    (Apple's fiscal Q1 ends in December), period-end months don't."""
    d = date.fromisoformat(end)
    label = d.strftime("%b %Y")
    return f"FY {label}" if period == "annual" else label


# Statement layout: (metric, label, format), with section headings as
# (None, heading, None). Order follows a standard 10-K presentation.
STATEMENT_ROWS: list[tuple[str | None, str, str | None]] = [
    (None, "Income statement", None),
    ("revenue", "Revenue", "money"),
    ("revenue_growth", "Revenue growth, year over year", "pct"),
    ("gross_profit", "Gross profit", "money"),
    ("gross_margin", "Gross margin", "pct"),
    ("operating_income", "Operating income", "money"),
    ("operating_margin", "Operating margin", "pct"),
    ("net_income", "Net income", "money"),
    ("net_margin", "Net margin", "pct"),
    ("eps_diluted", "Earnings per share (diluted)", "eps"),
    (None, "Cash flow", None),
    ("operating_cash_flow", "Operating cash flow", "money"),
    ("capex", "Capital expenditures", "money"),
    ("free_cash_flow", "Free cash flow", "money"),
    (None, "Balance sheet", None),
    ("cash", "Cash and equivalents", "money"),
    ("total_assets", "Total assets", "money"),
    ("total_liabilities", "Total liabilities", "money"),
    ("equity", "Shareholders' equity", "money"),
    ("long_term_debt", "Long-term debt", "money"),
]

KEY_STAT_LABELS: dict[str, tuple[str, str]] = {
    "revenue_ttm": ("Revenue, last 12 months", "money"),
    "net_income_ttm": ("Net income, last 12 months", "money"),
    "net_margin_ttm": ("Net margin, last 12 months", "pct"),
    "free_cash_flow_ttm": ("Free cash flow, last 12 months", "money"),
    "eps_diluted_fy": ("EPS (diluted), last fiscal year", "eps"),
    "cash": ("Cash and equivalents", "money"),
    "long_term_debt": ("Long-term debt", "money"),
    "revenue_growth_yoy": ("Revenue growth, latest quarter", "pct"),
}


def statement_csv(columns: list[dict], period: str) -> str:
    """The statement as CSV with raw numbers (not display strings), one row
    per metric — what someone downloading it wants to put in a spreadsheet."""
    import csv
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["metric", *[period_label(c["end"], period) for c in columns]])
    for metric, label, kind in STATEMENT_ROWS:
        if metric is None:
            continue
        writer.writerow([label, *[
            "" if c["values"].get(metric) is None else c["values"][metric] for c in columns
        ]])
    return buf.getvalue()


def is_recent(filed_at: str | None, *, days: int = 7, today: date | None = None) -> bool:
    if not filed_at:
        return False
    return ((today or date.today()) - date.fromisoformat(filed_at)).days <= days


# --- names ---------------------------------------------------------------------

# EDGAR files many company names in capitals ("AMAZON COM INC"). For display
# only: the raw name stays in the data. Names the generic rule would get wrong
# (a brand with its own capitalisation, a dot EDGAR dropped) are listed.
NAME_OVERRIDES: dict[str, str] = {
    "AMAZON COM INC": "Amazon.com Inc",
    "JPMORGAN CHASE & CO": "JPMorgan Chase & Co",
    "NVIDIA CORP": "NVIDIA Corp",
    "UNITEDHEALTH GROUP INC": "UnitedHealth Group Inc",
    "MICROSOFT CORP": "Microsoft Corp",
    "VISA INC.": "Visa Inc.",
}
# Words that stay in capitals when everything else is title-cased.
_KEEP_UPPER = {"LLC", "LP", "LLP", "USA", "US", "UK", "NV", "SA", "AG", "REIT", "ETF"}
_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


def display_name(name: str | None) -> str:
    """'AMAZON COM INC' -> 'Amazon.com Inc'. A name that already has lower-case
    letters ('Apple Inc.') was styled by its filer and is left alone; an
    all-capitals name uses NAME_OVERRIDES, else is title-cased word by word."""
    name = " ".join((name or "").split())
    if not name or any(ch.islower() for ch in name):
        return name
    if name in NAME_OVERRIDES:
        return NAME_OVERRIDES[name]

    def fix(match: re.Match) -> str:
        word = match.group(0)
        return word if word in _KEEP_UPPER else word.capitalize()

    return _WORD.sub(fix, name)


def display_ticker(ticker: str | None) -> str:
    return (ticker or "").strip().upper()


def company_label(ticker: str, name: str) -> str:
    """'AMZN · Amazon.com Inc' — one way to name a company in pickers and lists."""
    return f"{display_ticker(ticker)} · {display_name(name)}"


# --- answers -------------------------------------------------------------------

ANSWERED, INSUFFICIENT_EVIDENCE, MODEL_UNAVAILABLE = (
    "answered", "insufficient_evidence", "model_unavailable",
)


def answer_state(answer: dict) -> str:
    """Which of the three outcomes a /qa response is. The API's answer_status
    wins; an older API without it is read from the claims, as before."""
    status = answer.get("answer_status")
    if status in (ANSWERED, INSUFFICIENT_EVIDENCE, MODEL_UNAVAILABLE):
        return status
    return ANSWERED if answer.get("claims") else INSUFFICIENT_EVIDENCE


def answer_summary(answer: dict, citations: list[dict]) -> tuple[str, str]:
    """(label, st.status state) for the step shown while and after asking.
    Only a real answer is 'complete'; no model reply is plain 'No answer this
    time', never dressed up as success."""
    state = answer_state(answer)
    if state == MODEL_UNAVAILABLE:
        return "No answer this time", "error"
    if state == INSUFFICIENT_EVIDENCE:
        return "Searched the filings; not enough evidence to answer", "complete"
    n = len(citation_numbers(answer.get("claims") or []))
    return f"Answered from {_plural(n, 'source')}", "complete"


def answer_markdown(question: str, answer: dict, citations: list[dict]) -> str:
    """The answer as a Markdown document: question, answer, the claims with
    their source numbers, then every source in full (ticker, form, date,
    section, accession, link and the cited passage)."""
    lines = [f"# {question}", "", answer.get("answer", "").strip(), ""]
    claims = answer.get("claims") or []
    numbers = citation_numbers(claims)
    if claims:
        lines += ["## What this is based on", ""]
        for claim in claims:
            refs = "".join(f"[{numbers[cid]}]" for cid in claim.get("chunk_ids", []))
            lines.append(f"- {claim['text']} {refs}".rstrip())
        lines.append("")
    by_id = {c["chunk_id"]: c for c in citations}
    if numbers:
        lines += ["## Sources", ""]
    for chunk_id, n in numbers.items():
        c = by_id.get(chunk_id)
        if c is None:
            lines += [f"[{n}] Source passage {chunk_id} is no longer in the database.", ""]
            continue
        lines += [
            f"### [{n}] {source_title(c)}",
            "",
            f"- Company: {display_name(c['company'])} ({display_ticker(c['ticker'])})",
            f"- Form: {c['form_type']}",
            f"- Filed: {format_date(c['filed_at'])}",
            f"- Section: {section_label(c['section'])}",
            f"- Accession: {c['accession_no']}",
            f"- Link: {c['edgar_url']}",
            "",
            f"> {' '.join(c['text'].split())}",
            "",
        ]
    lines += [f"_{searched_label(answer)}. Generated by FilingSage from SEC filings._", ""]
    return "\n".join(lines)


def answer_filename(question: str, *, ext: str = "md") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", question.lower()).strip("-")[:50].strip("-")
    return f"filingsage-{slug or 'answer'}.{ext}"


# Follow-up question templates live with the other example questions
# (examples.py): one place to check them against the live system.
def follow_up_questions(
    question: str, answer: dict, citations: list[dict], *, count: int = 3
) -> list[str]:
    """Next questions to offer after an answer, from fixed templates keyed to
    the section of the top source and filled with its company's name. No model
    call. Nothing for an answer without sources, and never the question just asked."""
    if answer_state(answer) != ANSWERED:
        return []
    numbers = citation_numbers(answer.get("claims") or [])
    by_id = {c["chunk_id"]: c for c in citations}
    top = next((by_id[cid] for cid in numbers if cid in by_id), None)
    if top is None:
        return []
    company = display_name(top["company"])
    candidates = [*FOLLOW_UP_TEMPLATES.get(top["section"], []), *FOLLOW_UP_DEFAULT]
    asked = " ".join(question.lower().split())
    out: list[str] = []
    for template in candidates:
        text = template.format(company=company)
        if " ".join(text.lower().split()) != asked and text not in out:
            out.append(text)
    return out[:count]


# --- sparkline and feed --------------------------------------------------------


def sparkline_bars(series: list[dict], *, height: int = 28) -> list[dict]:
    """Bar geometry for a revenue sparkline: one bar per quarter, oldest first,
    heights proportional to revenue from a zero baseline (never stretched to the
    min, so a flat company looks flat). Negative or missing values draw as the
    thinnest visible bar."""
    values = [max(p["value"] or 0, 0) for p in series]
    top = max(values, default=0)
    bars = []
    for point, value in zip(series, values, strict=True):
        h = max(round(height * value / top), 2) if top else 2
        bars.append({
            "height": h, "derived": bool(point.get("derived")),
            "end": point["end"], "value": point["value"],
        })
    return bars


def sparkline_svg(series: list[dict], *, width: int = 128, height: int = 28) -> str:
    """The sparkline as inline SVG: thin bars, derived quarters lighter, no
    axes. The title and aria-label carry the first and last figures so it
    isn't a picture only."""
    bars = sparkline_bars(series, height=height)
    if not bars:
        return ""
    step = width / len(bars)
    bar_w = max(step * 0.5, 2)
    rects = "".join(
        f'<rect x="{i * step + (step - bar_w) / 2:.1f}" y="{height - b["height"]}" '
        f'width="{bar_w:.1f}" height="{b["height"]}" rx="1.5" fill="#1478A0" '
        f'opacity="{0.4 if b["derived"] else 1}"/>'
        for i, b in enumerate(bars)
    )
    first, last = series[0], series[-1]
    label = (
        f"Quarterly revenue from {period_label(first['end'], 'quarter')} "
        f"({money(first['value'])}) to {period_label(last['end'], 'quarter')} "
        f"({money(last['value'])})"
    )
    return (
        f'<svg class="fs-spark" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{html.escape(label)}"><title>{html.escape(label)}</title>{rects}</svg>'
    )


FORM_FEED_TEXT = {"10-K": "Annual report", "10-Q": "Quarterly report"}


def feed_text(filing: dict) -> str:
    """What a filing is, for the latest-filings feed: an 8-K's events in plain
    language, else the form's own name."""
    if filing.get("events"):
        return "; ".join(filing["events"])
    return FORM_FEED_TEXT.get(filing["form_type"], FORM_DESCRIPTIONS.get(filing["form_type"], "Filing"))
