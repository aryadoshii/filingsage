"""Sectioning patterns seen in real filings (decision #42). Each fixture is a
trimmed snippet of one filer's bronze HTML."""

from pathlib import Path

import pytest

from filingsage.parsing import sections
from filingsage.parsing.html import html_to_lines
from filingsage.parsing.sections import OTHER_SECTION, split_sections

FIXTURES = Path(__file__).parent / "fixtures" / "sections"


def _lines(name: str) -> list[str]:
    return html_to_lines((FIXTURES / name).read_text())


def _split(lines: list[str], form: str) -> dict[str, str]:
    got: dict[str, str] = {}
    for s in split_sections(lines, form):
        got[s.key] = got.get(s.key, "") + s.text
    return got


def test_cross_references_on_their_own_lines_do_not_start_sections():
    lines = _lines("visa_10k_2026_cross_reference.html")
    assert "Item 7" in lines and "Item 8" in lines  # the markup really does isolate them

    got = _split(lines, "10-K")

    assert set(got) == {"risk_factors"}  # not mdna, not financial_statements
    assert "of this report." in got["risk_factors"]
    assert "Litigation Risks" in got["risk_factors"]  # the text after the reference stays


@pytest.mark.parametrize("before", [
    "See", "included in", "described in Part II,", "refer to", "the discussion in Part I and",
    "under the heading “",
])
def test_an_item_line_after_a_mid_sentence_line_is_not_a_heading(before):
    lines = ["Item 1A.", "Risk Factors", "Prose. " * 20, before, "Item 8", "of this report."]

    assert set(_split(lines, "10-K")) == {"risk_factors"}


@pytest.mark.parametrize("before", [
    "None.", "42", "PART II", "Check-in", '(see "Risk Factors.")', "Table of Contents",
])
def test_a_heading_after_a_finished_line_still_starts_a_section(before):
    lines = ["Item 1A.", "Risk Factors", "Prose. " * 20, before, "Item 7.", "MD&A", "More. " * 20]

    assert set(_split(lines, "10-K")) == {"risk_factors", "mdna"}


def test_content_after_an_index_of_page_numbers_is_kept_as_other(monkeypatch):
    monkeypatch.setattr(sections, "OTHER_MIN_CHARS", 1_000)  # the snippet is trimmed
    lines = _lines("jpm_10q_2026_index_then_content.html")

    found = split_sections(lines, "10-Q")

    other = [s for s in found if s.key == OTHER_SECTION]
    assert len(other) == 1
    assert "Consolidated financial highlights (unaudited)" in other[0].text
    assert "Total net revenue" in other[0].text
    assert other[0].heading == sections.OTHER_HEADING and other[0].item_no == ""
    # The index itself stays where the Item headings put it: nothing is guessed.
    assert "Total net revenue" not in "".join(s.text for s in found if s.key != OTHER_SECTION)


def test_statements_printed_under_item_15_are_kept_as_other(monkeypatch):
    monkeypatch.setattr(sections, "OTHER_MIN_CHARS", 500)
    got = _split(_lines("nvda_10k_2026_item15.html"), "10-K")

    assert "Schedule II Valuation and Qualifying Accounts" in got[OTHER_SECTION]
    assert got["financial_statements"].startswith("The information required by this Item")


def test_an_ordinary_exhibit_list_is_still_left_out():
    """The real threshold: tracked filers' exhibit lists are under 20,000
    characters, and none of this snippet should become "other"."""
    assert OTHER_SECTION not in _split(_lines("nvda_10k_2026_item15.html"), "10-K")


def test_threshold_is_on_the_untracked_stretch_only():
    long = "x" * sections.OTHER_MIN_CHARS
    assert set(_split(["Item 15.", "Exhibits", long], "10-K")) == {OTHER_SECTION}
    assert _split(["Item 15.", "Exhibits", long[:-100]], "10-K") == {}
    # A long tracked section keeps its own name.
    assert set(_split(["Item 7.", "MD&A", long], "10-K")) == {"mdna"}


def test_8k_items_keep_their_own_keys_however_long():
    got = _split(["Item 3.02", "Unregistered Sales", "x" * sections.OTHER_MIN_CHARS], "8-K")

    assert set(got) == {"item_3_02"}


def test_hidden_xbrl_header_is_not_document_text():
    html = (FIXTURES / "aapl_8k_2026_ix_header.html").read_text()
    assert "us-gaap:CommonStockMember" in html  # it is in the markup

    lines = html_to_lines(html)

    assert lines[-1] == "Chief Financial Officer"
    assert not any("us-gaap" in line or "aapl:" in line for line in lines)
