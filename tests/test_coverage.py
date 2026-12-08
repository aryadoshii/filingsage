"""Section coverage measurement (parsing/coverage.py) — what `cli
audit-coverage` reports. Pure functions; the database half is in
test_rebuild.py."""

from datetime import date

from filingsage.parsing.coverage import FilingCoverage, measure, report

BODY = "The Company sells widgets in many markets around the world. " * 20  # > 500 chars


def _coverage(html: str, form: str = "10-K") -> FilingCoverage:
    return measure(html, ticker="ACME", company="Acme Corp", accession_no="acc-1",
                   form_type=form, filed_at=date(2026, 1, 2))


def _filing(ticker: str, chars: dict[str, int], doc: int = 1000, form: str = "10-Q"):
    return FilingCoverage(ticker, f"{ticker}-acc", form, date(2026, 1, 2), doc, chars)


def test_measure_counts_section_text_against_the_whole_document():
    html = (f"<body><p>{'Cover page words. ' * 10}</p><p>Item 1. Business</p><p>{BODY}</p>"
            "<p>Item 3. Legal Proceedings</p><p>Refer to Note 9 for a description of matters "
            "that are pending.</p></body>")

    got = _coverage(html)

    assert set(got.section_chars) == {"business", "legal_proceedings"}
    assert got.tracked_chars == sum(got.section_chars.values()) < got.doc_chars
    assert got.missing == ["risk_factors", "mdna", "market_risk", "financial_statements"]
    assert got.short == ["legal_proceedings"]  # present, but under 500 characters


def test_other_text_is_indexed_but_not_tracked():
    got = _filing("ACME", {"mdna": 100, "other": 700})

    assert (got.tracked_pct, got.indexed_pct) == (10.0, 80.0)


def test_expected_sections_depend_on_the_form():
    assert "business" in _filing("A", {}, form="10-K").missing
    assert "business" not in _filing("A", {}, form="10-Q").missing


def test_an_empty_document_is_zero_percent_not_a_crash():
    assert _filing("A", {}, doc=0).tracked_pct == 0.0


def test_report_pools_characters_per_ticker_and_ranks_the_worst():
    rows = [
        _filing("AAA", {"mdna": 900}, doc=1000),
        _filing("AAA", {"mdna": 100}, doc=9000),
        _filing("BBB", {"mdna": 800}, doc=1000),
    ]

    text = report(rows, worst=1)

    per_ticker = text.split("Per ticker")[1].split("Worst")[0]
    aaa = next(line for line in per_ticker.splitlines() if line.startswith("AAA"))
    assert "10.0%" in aaa  # 1,000 of 10,000 pooled — not the mean of 90% and 1.1%
    worst = text.split("Worst 1")[1]
    assert "AAA" in worst and "BBB" not in worst
    assert "1.1%" in worst


def test_report_with_nothing_to_measure_says_so():
    assert report([]) == "No 10-K or 10-Q filings with a bronze file."
