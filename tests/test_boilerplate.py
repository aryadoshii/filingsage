"""Page-furniture stripping (parsing/boilerplate.py). Half of these tests are
about what must NOT be removed: a wrongly kept footer is noise, a wrongly
removed line is lost content."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pyarrow.parquet as pq

from filingsage.connectors.models import FilingRef
from filingsage.parsing.boilerplate import strip_boilerplate
from filingsage.parsing.html import html_to_lines
from filingsage.parsing.silver import parse_to_silver

AAPL_PAGES = Path(__file__).parent / "fixtures" / "boilerplate" / "aapl_10k_2025_pages.html"


def strip(lines, company="Acme Corp"):
    return strip_boilerplate(lines, company=company)


# --- real Apple pages -------------------------------------------------------


def test_real_apple_10k_footers_are_removed_and_the_sentences_kept():
    lines = html_to_lines(AAPL_PAGES.read_text())
    result = strip(lines, "Apple Inc.")

    assert result.counts["footers"] == 3
    assert not any("2025 Form 10-K |" in ln for ln in result.lines)
    # Only the three footer lines went; every other line is untouched, in order.
    assert result.lines == [ln for ln in lines if not ln.startswith("Apple Inc. | 2025 Form 10-K |")]
    text = " ".join(result.lines)
    assert "infringing on its intellectual property. The Company’s ability to compete" in text
    # Sentences that merely mention the forms are content.
    assert "Annual Reports on Form 10-K, Quarterly Reports on Form 10-Q" in text


# --- footers ----------------------------------------------------------------


def test_slash_style_footers_are_removed():
    lines = ["a", "JPMorgan Chase & Co./2025 Form 10-K", "b", "JPMorgan Chase & Co./2025 Form 10-K",
             "c", "JPMorgan Chase & Co./2025 Form 10-K"]
    assert strip(lines).lines == ["a", "b", "c"]


def test_a_footer_shape_seen_fewer_than_three_times_is_kept():
    lines = ["Exhibit | 2025 Form 10-K | 2", "text", "Exhibit | 2025 Form 10-K | 3"]
    assert strip(lines, "Acme Corp").lines == lines


def test_the_filing_companys_own_footer_goes_even_if_seen_once():
    result = strip(["text", "Acme Corp | 2025 Form 10-K | 2"], "Acme Corp")
    assert result.lines == ["text"] and result.counts["inline_fragments"] == 1


def test_repeated_content_lines_are_never_removed_just_for_repeating():
    lines = ["Total", "(in millions)", "Year Ended December 31,",
             "Current Report on Form 8-K (File No. 001-37580)"] * 5
    result = strip(lines)
    assert result.lines == lines and result.total == 0


# --- inline fragments -------------------------------------------------------


def test_a_footer_glued_into_a_sentence_is_cut_out():
    result = strip(["its intellectual property. Apple Inc. | 2025 Form 10-K | 2 The Company’s ability"],
                   "Apple Inc.")
    assert result.lines == ["its intellectual property. The Company’s ability"]
    assert result.counts["inline_fragments"] == 1


def test_inline_removal_is_anchored_on_the_filing_company():
    line = "As noted in Other Co | 2025 Form 10-K | 2 the terms differ."
    assert strip([line], "Apple Inc.").lines == [line]
    mention = "Apple Inc. filed its 2025 Form 10-K on October 31."
    assert strip([mention], "Apple Inc.").lines == [mention]


# --- table of contents ------------------------------------------------------


def test_table_of_contents_links_including_split_ones_are_removed():
    lines = ["a", "Table of Contents", "b", "Table of", "Contents", "c", "Table", "of Contents", "d"]
    result = strip(lines)
    assert result.lines == ["a", "b", "c", "d"]
    assert result.counts["toc_links"] == 5


def test_a_sentence_mentioning_the_table_of_contents_is_kept():
    line = "See the Table of Contents for a list of exhibits."
    assert strip([line]).lines == [line]


# --- page numbers -----------------------------------------------------------


def test_page_numbers_next_to_furniture_and_in_sequence_are_removed():
    lines = ["a", "29", "Table of Contents", "b", "30", "Table of Contents",
             "c", "31.", "Table of Contents", "d"]
    result = strip(lines)
    assert result.lines == ["a", "b", "c", "d"]
    assert result.counts["page_numbers"] == 3


def test_numbers_in_tables_are_kept():
    table = ["Revenue", "29", "30", "31", "Margin", "7.5"]
    assert strip(table).lines == table  # no furniture nearby


def test_a_table_value_out_of_page_sequence_is_kept_even_next_to_a_header():
    lines = ["29", "Table of Contents", "total shares", "450", "Table of Contents",
             "30", "Table of Contents"]
    assert "450" in strip(lines).lines


def test_a_note_number_after_a_page_header_is_kept():
    """UnitedHealth: "12 / Table of Contents / 9. / Segment Information"."""
    lines = ["12", "Table of Contents", "9.", "Segment Information",
             "13", "Table of Contents", "10.", "Dividends"]
    result = strip(lines)
    assert result.lines == ["9.", "Segment Information", "10.", "Dividends"]


def test_explicit_page_markers_are_removed():
    lines = ["a", "Page 2", "B", "- 3 -", "C", "F-12", "D"]
    assert strip(lines).lines == ["a", "B", "C", "D"]


def test_cross_references_split_out_of_a_sentence_are_kept():
    """JPMorgan: "Refer to Compliance Risk Management on / page 150 / for ..."."""
    lines = ["Refer to Compliance Risk Management on", "page 150", "for further information.",
             "Fair value option", "page 196", "Derivative instruments",
             "as described on", "F-12", "and in Note 3."]
    assert strip(lines).lines == lines


# --- running headers --------------------------------------------------------


def test_repeated_part_item_page_headers_keep_only_the_first():
    page = lambda n, body: [str(n), "PART II", "Item 8", body]  # noqa: E731
    lines = ["ITEM 8. FINANCIAL STATEMENTS", *page(52, "x"), *page(53, "y"), *page(54, "z")]
    result = strip(lines)
    assert result.lines == ["ITEM 8. FINANCIAL STATEMENTS", "PART II", "Item 8", "x", "y", "z"]
    assert result.counts["running_headers"] == 4 and result.counts["page_numbers"] == 3


def test_real_item_headings_are_never_treated_as_page_headers():
    lines = ["PART II", "Item 8.", "Financial Statements"] * 3
    assert strip(lines).lines == lines


def test_company_name_headers_go_only_next_to_a_toc_link():
    lines = ["Table of Contents", "Alphabet Inc.", "a", "Table of Contents", "Alphabet Inc.", "b",
             "Table of Contents", "Alphabet Inc.", "c", "Alphabet Inc.", "signature"]
    result = strip(lines, "Alphabet Inc.")
    assert result.lines == ["Alphabet Inc.", "a", "b", "c", "Alphabet Inc.", "signature"]


def test_repeated_notes_headers_keep_their_first_occurrence():
    header = "Notes to Consolidated Financial Statements"
    result = strip([header, "a", header, "b", header, "c"])
    assert result.lines == [header, "a", "b", "c"]


# --- through the silver layer -----------------------------------------------


def test_parse_to_silver_strips_before_sectioning_and_reports_counts(tmp_path):
    paragraph = "We compete in markets that change quickly and where rivals are large. " * 3
    body = "".join(
        f"<p>{paragraph} {i}</p><p>Apple Inc. | 2025 Form 10-K | {i}</p>" for i in range(1, 4)
    )
    bronze = tmp_path / "doc.htm"
    bronze.write_text(f"<html><body><p>Item 1A. Risk Factors</p>{body}</body></html>")
    ref = FilingRef(cik=320193, ticker="AAPL", company="Apple Inc.", accession_number="a-1",
                    form_type="10-K", filed_at=date(2025, 10, 31), primary_document="doc.htm")

    result = parse_to_silver(bronze, ref, tmp_path / "silver")

    assert result.stripped["footers"] == 3
    [text] = pq.read_table(result.silver_path).column("text").to_pylist()
    assert "Form 10-K |" not in text and "We compete" in text
