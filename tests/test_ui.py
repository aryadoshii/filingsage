"""Dashboard (ui/) — the framework-free parts: display helpers and the HTTP
client. No Streamlit and no running API: the client is exercised against
httpx.MockTransport, so every error path is checked without a network.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from filingsage_ui import format as fmt
from filingsage_ui.api import ApiError, FilingSageClient

# --- format helpers ----------------------------------------------------------


def test_known_sections_get_reader_friendly_names():
    assert fmt.section_label("risk_factors") == "Risk factors"
    assert fmt.section_label("mdna") == "Management's discussion (MD&A)"


def test_generic_8k_items_and_unknown_keys_still_read_cleanly():
    assert fmt.section_label("item_3.02") == "Item 3.02"
    assert fmt.section_label("something_new") == "Something new"
    # Never labelled as if it were a known part of the filing.
    assert fmt.section_label("other") == "Unsectioned filing text"
    assert fmt.section_label("press_release") == "Earnings press release (Exhibit 99.1)"


def test_status_labels_use_plain_language_and_a_tone():
    assert fmt.status_label("embedded") == ("Searchable", "good")
    assert fmt.status_label("quarantined") == ("Couldn't parse", "bad")
    assert fmt.status_label("brand_new_status") == ("Brand_new_status", "pending")


def test_dates_are_unambiguous():
    assert fmt.format_date("2025-10-31") == "31 Oct 2025"
    assert fmt.format_date(None) == "—"


def test_relative_time_buckets():
    now = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    assert fmt.relative_time(now - timedelta(seconds=20), now=now) == "just now"
    assert fmt.relative_time(now - timedelta(minutes=5), now=now) == "5 min ago"
    assert fmt.relative_time(now - timedelta(hours=1), now=now) == "1 hour ago"
    assert fmt.relative_time((now - timedelta(days=3)).isoformat(), now=now) == "3 days ago"
    assert fmt.relative_time(None) == "never"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(" aapl ", "AAPL"), ("BRK.B", "BRK.B"), ("", None), ("not a ticker", None), ("1ABC", None)],
)
def test_ticker_normalization(raw, expected):
    assert fmt.normalize_ticker(raw) == expected


def test_citation_numbers_follow_first_appearance_and_stay_stable():
    claims = [{"chunk_ids": [40, 12]}, {"chunk_ids": [12, 7]}, {"chunk_ids": [40]}]
    assert fmt.citation_numbers(claims) == {40: 1, 12: 2, 7: 3}


def test_excerpt_is_escaped_and_trimmed_at_a_word():
    out = fmt.excerpt_html("<script>alert(1)</script>  risk " + "word " * 400, max_chars=60)
    assert "<script>" not in out
    assert "&lt;script&gt;" in out
    assert out.endswith(" …")
    assert len(out) < 120


def test_event_details_are_human_readable():
    assert fmt.event_detail({"payload": {"chunk_count": 1}}) == "1 passage indexed"
    assert fmt.event_detail({"payload": {"section_count": 4}}) == "4 sections"
    assert fmt.event_detail({"payload": {"ticker": "AAPL", "form_type": "10-K"}}) == "AAPL 10-K"
    assert fmt.event_label("filing.embedded") == "Made searchable"


# --- API client ----------------------------------------------------------------


def _client(handler, token: str = "tok") -> FilingSageClient:
    return FilingSageClient(
        "http://api.test", ingest_token=token, transport=httpx.MockTransport(handler)
    )


def test_ask_sends_only_the_filters_that_are_set():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"answer": "ok", "claims": []})

    _client(handler).ask("What changed?", ticker="AAPL")

    assert seen == {"path": "/qa", "body": {"question": "What changed?", "ticker": "AAPL"}}


def test_citations_joins_ids_and_skips_the_call_when_empty():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["ids"])
        return httpx.Response(200, json=[])

    client = _client(handler)
    assert client.citations([]) == []
    client.citations([3, 1])

    assert calls == ["3,1"]


def test_track_sends_the_ingest_token_header():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["token"] = request.headers.get("x-ingest-token")
        seen["body"] = json.loads(request.content)
        return httpx.Response(202, json={"task_id": "t-1"})

    assert _client(handler).track(["NVDA"], limit=10) == "t-1"
    assert seen == {"token": "tok", "body": {"tickers": ["NVDA"], "limit": 10}}


def test_track_without_a_token_explains_how_to_fix_it():
    with pytest.raises(ApiError, match="INGEST_TOKEN"):
        _client(lambda r: httpx.Response(202, json={}), token="").track(["NVDA"], limit=1)


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (429, {"detail": "Rate limit exceeded"}, "Too many questions"),
        (503, {"detail": "Q&A is temporarily unavailable"}, "docker compose logs api"),
        (422, {"detail": [{"msg": "field required"}]}, "field required"),
        (404, {}, "rejected the request"),
    ],
)
def test_http_errors_become_actionable_messages(status, body, message):
    client = _client(lambda r: httpx.Response(status, json=body))
    with pytest.raises(ApiError, match=message):
        client.stats()


def test_unreachable_api_names_the_url_and_the_fix():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ApiError, match=r"api\.test.*docker compose ps"):
        _client(handler).health()


# --- numbers and statements ------------------------------------------------------


def test_money_uses_finance_scales_and_a_real_minus_sign():
    assert fmt.money(391_035_000_000) == "$391.0B"
    assert fmt.money(1_234_000_000_000) == "$1.2T"
    assert fmt.money(512_300_000) == "$512.3M"
    assert fmt.money(12_345) == "$12,345"
    assert fmt.money(-2_100_000_000) == "−$2.1B"
    assert fmt.money(None) == "—"


def test_percentages_and_per_share_values():
    assert fmt.pct(0.2456) == "24.6%"
    assert fmt.pct(0.12, signed=True) == "+12.0%"
    assert fmt.pct(-0.041, signed=True) == "−4.1%"
    assert fmt.per_share(6.4) == "$6.40"
    assert fmt.per_share(None) == "—"


def test_period_labels_use_the_month_the_period_ended():
    assert fmt.period_label("2025-09-27", "quarter") == "Sep 2025"
    assert fmt.period_label("2025-09-27", "annual") == "FY Sep 2025"


def test_statement_csv_has_raw_numbers_and_skips_section_headings():
    columns = [
        {"end": "2025-06-28", "values": {"revenue": 120.0, "net_margin": None}, "derived": []},
        {"end": "2025-09-27", "values": {"revenue": 136.0, "net_margin": 0.2}, "derived": []},
    ]
    lines = fmt.statement_csv(columns, "quarter").splitlines()

    assert lines[0] == "metric,Jun 2025,Sep 2025"
    assert "Revenue,120.0,136.0" in lines
    assert "Net margin,,0.2" in lines  # missing value is blank, not zero
    assert not any(line.startswith("Income statement") for line in lines)


def test_recent_filings_are_flagged_for_a_week():
    from datetime import date
    assert fmt.is_recent("2026-10-01", today=date(2026, 10, 4))
    assert not fmt.is_recent("2026-09-20", today=date(2026, 10, 4))
    assert not fmt.is_recent(None)


# --- pipeline health: event labels, dependency status, new client calls ------

_SRC = __import__("pathlib").Path(__file__).resolve().parent.parent / "src" / "filingsage"


def _emitted_event_types() -> set[str]:
    """Every event type string the backend source mentions in quotes."""
    import re

    pattern = re.compile(r'"((?:filing|company|ingest|pipeline)\.[a-z_]+)"')
    return {m for path in _SRC.rglob("*.py") for m in pattern.findall(path.read_text())}


def test_every_event_the_backend_emits_has_a_plain_language_label():
    """'Nothing raw like "company.refreshed" may appear in the UI' — checked
    against the backend's own source, so a new event type can't slip in."""
    types = _emitted_event_types()
    assert {"company.refreshed", "filing.failed", "pipeline.reconciled"} <= types  # scan works
    for event_type in types:
        label = fmt.event_label(event_type, {"step": "fetch"})
        assert "." not in label and "_" not in label, f"{event_type} shows as {label!r}"


def test_new_event_labels():
    assert fmt.event_label("company.refreshed") == "Financials refreshed"
    assert fmt.event_label("company.refresh_failed") == "Financials refresh failed"
    assert fmt.event_label("ingest.completed") == "Checked EDGAR"
    assert fmt.event_label("filing.requeued") == "Retried"
    assert fmt.event_label("pipeline.reconciled") == "Checked for stuck filings"
    assert fmt.event_label("filing.failed", {"step": "fetch"}) == "Failed at download"
    assert fmt.event_label("filing.failed", {"step": "embed"}) == "Failed at indexing"
    # An event type the dashboard doesn't know yet still reads as words.
    assert fmt.event_label("analysis.completed") == "Analysis completed"


def test_new_event_details():
    def detail(kind: str, payload: dict) -> str:
        return fmt.event_detail({"type": kind, "payload": payload})

    assert detail("company.refreshed", {"facts": 412}) == "412 financial facts"
    assert detail("ingest.completed", {"inserted": 1}) == "1 new filing"
    assert detail("ingest.completed", {"inserted": 0}) == "0 new filings"
    assert detail("filing.failed", {"error": "ConnectError: down", "attempts": 5}) == (
        "ConnectError: down (after 5 attempts)"
    )
    assert detail("company.refresh_failed", {"error": "HTTPStatusError: 404", "attempts": 1}) == (
        "HTTPStatusError: 404"
    )
    assert detail("filing.requeued", {"from_status": "parsed"}) == "Was stuck at: Parsed"
    assert detail("filing.recovery_reset", {"reason": "bronze missing on disk"}).startswith(
        "Downloaded file was missing"
    )
    assert detail("pipeline.reconciled", {"requeued": 0}) == "Nothing stuck"
    assert detail("pipeline.reconciled", {"requeued": 3, "needs_attention": 1}) == (
        "3 stuck filings retried; 1 need attention"
    )


def test_event_subjects_name_groups_in_words():
    assert fmt.event_subject({"entity_id": "watchlist"}) == "All tracked companies"
    assert fmt.event_subject({"entity_id": "pipeline"}) == "All filings"
    assert fmt.event_subject({"entity_id": "AAPL"}) == "AAPL"


def test_dependency_status_treats_anything_but_ok_as_down():
    assert fmt.dependency_status({"postgres": "ok", "redis": "down"}) == [
        ("Postgres", True), ("Redis", False), ("Qdrant", False),  # unreported = down
    ]


def test_readiness_returns_the_body_even_when_the_api_says_not_ready():
    body = {"postgres": "ok", "redis": "down", "qdrant": "ok"}
    api = _client(lambda request: httpx.Response(503, json=body))
    assert api.readiness() == body


def test_a_503_from_other_endpoints_is_still_an_error():
    api = _client(lambda request: httpx.Response(503, json={"detail": "Q&A is unavailable."}))
    with pytest.raises(ApiError):
        api.stats()


def test_needs_attention_calls_its_endpoint():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, dict(request.url.params)))
        return httpx.Response(200, json=[])

    assert _client(handler).needs_attention(limit=10) == []
    assert seen == [("/filings/needs-attention", {"limit": "10"})]


# --- data notes ---------------------------------------------------------------

NOTE_W_OLD = {"severity": "warning", "metric": "net_margin", "period_end": "2025-06-30", "message": "a"}
NOTE_W_NEW = {"severity": "warning", "metric": "net_margin", "period_end": "2026-06-30", "message": "b"}
NOTE_INFO = {"severity": "info", "metric": "revenue", "period_end": "2026-09-30", "message": "c"}


def test_data_notes_list_warnings_first_then_newest_first():
    assert fmt.sorted_notes([NOTE_INFO, NOTE_W_OLD, NOTE_W_NEW]) == [NOTE_W_NEW, NOTE_W_OLD, NOTE_INFO]


def test_each_note_names_its_line_and_period_in_words():
    assert fmt.note_title(NOTE_W_NEW) == "Net margin · period ending 30 Jun 2026"
    assert fmt.note_title({"metric": "operating_income", "period_end": None}) == "Operating income"


def test_the_expander_label_counts_warnings_and_notes():
    assert fmt.data_notes_label([NOTE_W_NEW]) == "Data notes · 1 warning"
    assert fmt.data_notes_label([NOTE_W_NEW, NOTE_W_OLD, NOTE_INFO]) == "Data notes · 2 warnings, 1 note"
    assert fmt.data_notes_label([NOTE_INFO]) == "Data notes · 1 note"


def test_note_html_is_escaped_and_keeps_dollar_amounts_literal():
    html_out = fmt.data_note_html({**NOTE_W_NEW, "message": "Net income $112.2B on <b>$119.8B</b>"})
    assert "$112.2B" in html_out and "&lt;b&gt;" in html_out and "<b>" not in html_out
    assert 'class="fs-datanote warn"' in html_out and ">Warning<" in html_out
    assert ">Note<" in fmt.data_note_html(NOTE_INFO)


def test_the_searched_label_says_what_an_answer_came_from():
    named = {"scope_ticker": "AMZN", "scope_source": "question"}
    assert fmt.searched_label({**named, "scope_recency": "recent", "scope_since": "2026-06-11"}) == (
        "Searched AMZN filings from the last 6 months (company named in your question)"
    )
    assert fmt.searched_label({"scope_ticker": "AMZN", "scope_recency": "expanded"}) == (
        "Searched AMZN filings of any date: nothing matched in the last 6 months"
    )
    assert fmt.searched_label({"scope_since": "2025-01-01"}) == (
        "Searched all companies' filings filed since 1 Jan 2025"
    )
    assert fmt.searched_label({}) == "Searched all companies' filings"


def test_a_missing_model_reply_is_not_shown_as_missing_evidence():
    from filingsage.gold.qa import _MODEL_UNAVAILABLE_MESSAGE

    assert fmt.MODEL_UNAVAILABLE_MESSAGE == _MODEL_UNAVAILABLE_MESSAGE
    assert fmt.model_unavailable({"answer_status": "model_unavailable", "claims": []}) is True
    assert fmt.model_unavailable({"answer_status": "insufficient_evidence", "claims": []}) is False
    assert fmt.model_unavailable({"answer_status": "answered", "claims": []}) is False
    assert fmt.model_unavailable({"answer": "from an API that predates the field"}) is False


# --- display names ------------------------------------------------------------


@pytest.mark.parametrize(("raw", "shown"), [
    ("AMAZON COM INC", "Amazon.com Inc"),            # override: EDGAR drops the dot
    ("JPMORGAN CHASE & CO", "JPMorgan Chase & Co"),  # override: brand capitalisation
    ("NVIDIA CORP", "NVIDIA Corp"),
    ("UNITEDHEALTH GROUP INC", "UnitedHealth Group Inc"),
    ("Apple Inc.", "Apple Inc."),                    # already styled: untouched
    ("Meta Platforms, Inc.", "Meta Platforms, Inc."),
    ("WALT DISNEY CO", "Walt Disney Co"),            # fallback: title-case
    ("MOODY'S CORP", "Moody's Corp"),                # str.title() would give "Moody'S"
    ("ACME HOLDINGS LLC", "Acme Holdings LLC"),      # kept-upper word
    ("  ACME   CORP ", "Acme Corp"),
    ("", ""),
    (None, ""),
])
def test_company_names_are_title_cased_for_display_only(raw, shown):
    assert fmt.display_name(raw) == shown


def test_ticker_and_label_are_consistent():
    assert fmt.display_ticker(" amzn ") == "AMZN"
    assert fmt.company_label("amzn", "AMAZON COM INC") == "AMZN · Amazon.com Inc"


# --- answer status ------------------------------------------------------------

CITATIONS = [
    {"chunk_id": 11, "ticker": "AAPL", "company": "Apple Inc.", "form_type": "10-K",
     "filed_at": "2025-10-31", "section": "risk_factors", "accession_no": "0000320193-25-000079",
     "edgar_url": "https://www.sec.gov/Archives/edgar/data/320193/x/aapl.htm",
     "text": "Competition   is intense\nin all markets."},
    {"chunk_id": 12, "ticker": "AAPL", "company": "Apple Inc.", "form_type": "8-K",
     "filed_at": "2026-01-29", "section": "press_release", "accession_no": "0000320193-26-000010",
     "edgar_url": "https://www.sec.gov/Archives/edgar/data/320193/y/ex99.htm", "text": "Revenue was $1."},
]
ANSWERED_BODY = {
    "answer": "Apple faces intense competition.", "answer_status": "answered",
    "claims": [{"text": "Competition is intense.", "chunk_ids": [11]},
               {"text": "Revenue was reported.", "chunk_ids": [12, 11]}],
    "confidence": "medium", "insufficient_evidence": False, "scope_ticker": "AAPL",
}
INSUFFICIENT_BODY = {"answer": "The filings don't say.", "answer_status": "insufficient_evidence",
                     "claims": [], "insufficient_evidence": True}
UNAVAILABLE_BODY = {"answer": "busy", "answer_status": "model_unavailable",
                    "claims": [], "insufficient_evidence": True}


def test_answer_state_reads_all_three_statuses():
    assert fmt.answer_state(ANSWERED_BODY) == "answered"
    assert fmt.answer_state(INSUFFICIENT_BODY) == "insufficient_evidence"
    assert fmt.answer_state(UNAVAILABLE_BODY) == "model_unavailable"


def test_answer_state_of_an_older_api_without_a_status_comes_from_the_claims():
    assert fmt.answer_state({"claims": [{"text": "x", "chunk_ids": [1]}]}) == "answered"
    assert fmt.answer_state({"claims": []}) == "insufficient_evidence"
    assert fmt.answer_state({"answer_status": "something_new", "claims": []}) == "insufficient_evidence"


def test_the_status_step_ends_matching_each_outcome():
    assert fmt.answer_summary(ANSWERED_BODY, CITATIONS) == ("Answered from 2 sources", "complete")
    label, state = fmt.answer_summary(INSUFFICIENT_BODY, [])
    assert state == "complete" and "not enough evidence" in label
    partial = {**ANSWERED_BODY, "answer_status": "insufficient_evidence", "insufficient_evidence": True}
    assert fmt.answer_summary(partial, CITATIONS) == ("Partial answer from 2 sources", "complete")
    # No model reply is never marked complete.
    assert fmt.answer_summary(UNAVAILABLE_BODY, []) == ("No answer this time", "error")


def test_one_source_reads_in_the_singular():
    one = {**ANSWERED_BODY, "claims": [{"text": "x", "chunk_ids": [11]}]}
    assert fmt.answer_summary(one, CITATIONS)[0] == "Answered from 1 source"


# --- markdown export ----------------------------------------------------------


def test_markdown_export_has_answer_claims_and_full_citations():
    md = fmt.answer_markdown("What are Apple's risks?", ANSWERED_BODY, CITATIONS)

    assert md.startswith("# What are Apple's risks?")
    assert "Apple faces intense competition." in md
    assert "- Competition is intense. [1]" in md
    assert "- Revenue was reported. [2][1]" in md          # numbering follows first appearance
    for expected in (
        "### [1] AAPL 10-K filed 31 Oct 2025, Risk factors",
        "- Company: Apple Inc. (AAPL)", "- Form: 10-K", "- Filed: 31 Oct 2025",
        "- Section: Risk factors", "- Accession: 0000320193-25-000079",
        "- Link: https://www.sec.gov/Archives/edgar/data/320193/x/aapl.htm",
        "> Competition is intense in all markets.",           # whitespace collapsed
        "- Section: Earnings press release (Exhibit 99.1)",
    ):
        assert expected in md
    assert "Searched AAPL filings" in md


def test_markdown_export_survives_a_citation_that_is_no_longer_stored():
    md = fmt.answer_markdown("q", ANSWERED_BODY, [CITATIONS[0]])

    assert "[2] Source passage 12 is no longer in the database." in md


def test_download_filename_is_a_safe_slug():
    assert fmt.answer_filename("What are Apple's main risks?") == "filingsage-what-are-apple-s-main-risks.md"
    assert fmt.answer_filename("???") == "filingsage-answer.md"
    assert "/" not in fmt.answer_filename("a/b\\c: d")


# --- follow-ups ----------------------------------------------------------------


def test_follow_ups_follow_the_section_of_the_top_source():
    risks = fmt.follow_up_questions("What are Apple's risks?", ANSWERED_BODY, CITATIONS)

    assert len(risks) == 3
    assert risks[0] == "What does Apple Inc. say about competition?"
    results_body = {**ANSWERED_BODY, "claims": [{"text": "x", "chunk_ids": [12]}]}
    results = fmt.follow_up_questions("q", results_body, CITATIONS)
    assert "What did Apple Inc. say about its outlook?" in results


def test_follow_ups_use_the_display_name_of_all_caps_companies():
    amazon = [{**CITATIONS[0], "company": "AMAZON COM INC", "section": "mdna"}]
    body = {**ANSWERED_BODY, "claims": [{"text": "x", "chunk_ids": [11]}]}

    assert all("Amazon.com Inc" in q for q in fmt.follow_up_questions("q", body, amazon))


def test_follow_ups_never_repeat_the_question_and_fall_back_to_generic_ones():
    asked = "What does Apple Inc. say about competition?"
    out = fmt.follow_up_questions(asked, ANSWERED_BODY, CITATIONS)
    assert asked not in out and len(out) == 3
    other = [{**CITATIONS[0], "section": "item_5.02"}]   # no templates for this section
    body = {**ANSWERED_BODY, "claims": [{"text": "x", "chunk_ids": [11]}]}
    assert fmt.follow_up_questions("q", body, other)[0] == "What are the biggest risks Apple Inc. describes?"


def test_no_follow_ups_unless_the_question_was_answered():
    assert fmt.follow_up_questions("q", INSUFFICIENT_BODY, CITATIONS) == []
    assert fmt.follow_up_questions("q", UNAVAILABLE_BODY, CITATIONS) == []
    assert fmt.follow_up_questions("q", ANSWERED_BODY, []) == []   # cited passages not found
    partial = {**ANSWERED_BODY, "answer_status": "insufficient_evidence"}
    assert fmt.follow_up_questions("q", partial, CITATIONS) == []


# --- sparkline and feed -------------------------------------------------------

SERIES = [
    {"end": "2025-03-29", "value": 100.0, "derived": False},
    {"end": "2025-06-28", "value": 50.0, "derived": False},
    {"end": "2025-09-27", "value": 200.0, "derived": True},
]


def test_sparkline_bars_scale_from_zero_and_flag_derived_quarters():
    bars = fmt.sparkline_bars(SERIES, height=40)

    assert [b["height"] for b in bars] == [20, 10, 40]
    assert [b["derived"] for b in bars] == [False, False, True]


def test_sparkline_bars_handle_empty_flat_and_non_positive_series():
    assert fmt.sparkline_bars([]) == []
    assert [b["height"] for b in fmt.sparkline_bars(SERIES[:1], height=28)] == [28]
    odd = [{"end": "2025-03-29", "value": -5.0}, {"end": "2025-06-28", "value": 0.0}]
    assert [b["height"] for b in fmt.sparkline_bars(odd)] == [2, 2]


def test_sparkline_is_thin_bars_with_a_text_alternative_and_no_axes():
    out = fmt.sparkline_html(SERIES, height=40)

    assert out.count("<i ") == 3
    assert out.count("opacity:0.4") == 1                           # the derived quarter
    assert "height:40px" in out                                    # the tallest bar
    assert "Mar 2025 ($100" in out and "Sep 2025 ($200" in out     # first and last figures
    assert "<svg" not in out  # Streamlit's sanitizer would drop it
    assert fmt.sparkline_html([]) == ""


def test_feed_text_names_8k_events_and_other_forms_plainly():
    assert fmt.feed_text({"form_type": "8-K", "events": ["Released earnings results"]}) == "Released earnings results"
    assert fmt.feed_text({"form_type": "8-K", "events": ["A", "B"]}) == "A; B"
    assert fmt.feed_text({"form_type": "10-K", "events": []}) == "Annual report"
    assert fmt.feed_text({"form_type": "10-Q"}) == "Quarterly report"
    assert fmt.feed_text({"form_type": "S-1", "events": []}) == "Filing"


def test_a_non_json_reply_becomes_a_readable_error_not_a_traceback():
    api = _client(lambda request: httpx.Response(200, text="<html>Bad gateway page</html>"))

    with pytest.raises(ApiError, match="couldn't read"):
        api.companies()
