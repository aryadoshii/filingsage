"""Parsing and chunking a press release (8-K Exhibit 99.1). Both fixtures are
real exhibits trimmed from bronze: NVIDIA's income statement (an HTML table),
and one slide of Tesla's update, which is an image with its text hidden behind
it and has no table.
"""

from __future__ import annotations

from pathlib import Path

from filingsage.gold.chunking import (
    MAX_CHUNK_TOKENS,
    _split_by_lines,
    chunk_sections,
    count_tokens,
)
from filingsage.parsing.html import html_to_lines
from filingsage.parsing.sections import PRESS_RELEASE_SECTION, Section
from filingsage.parsing.silver import press_release_section

FIXTURES = Path(__file__).parent / "fixtures" / "exhibits"
NVDA_RELEASE = (FIXTURES / "nvda_ex99_1_income_statement.htm").read_text()
TSLA_SLIDE = (FIXTURES / "tsla_ex99_1_slide.htm").read_text()
REVENUE_ROW = "Revenue $ 115,844 $ 57,006 $ 293,681 $ 147,811"


# --- parsing -----------------------------------------------------------------


def test_a_press_release_keeps_each_table_row_on_one_line():
    _, section = press_release_section(NVDA_RELEASE, "NVIDIA CORP")

    lines = section.text.split("\n")
    assert section.key == PRESS_RELEASE_SECTION
    assert section.heading == "Earnings press release (Exhibit 99.1)"
    assert REVENUE_ROW in lines
    assert "Cost of revenue 29,168 15,157 73,705 45,441" in lines
    assert lines[0].startswith("NVIDIA Announces Financial Results")  # no SGML wrapper


def test_filings_are_linearised_as_before():
    html = "<html><body><table><tr><td>Revenue</td><td>10</td></tr></table></body></html>"
    assert html_to_lines(html) == ["Revenue", "10"]
    assert html_to_lines(html, join_table_rows=True) == ["Revenue 10"]


def test_a_layout_table_does_not_swallow_the_table_inside_it():
    html = ("<table><tr><td><table><tr><td>Revenue</td><td>10</td></tr>"
            "<tr><td>Cost</td><td>4</td></tr></table></td></tr></table>")
    assert html_to_lines(html, join_table_rows=True) == ["Revenue 10", "Cost 4"]


def test_an_exhibit_of_images_only_yields_no_section():
    assert press_release_section('<html><body><img src="a.jpg"></body></html>')[1] is None


# --- chunking ----------------------------------------------------------------


def test_no_table_row_is_split_between_chunks():
    _, section = press_release_section(NVDA_RELEASE, "NVIDIA CORP")
    rows = section.text.split("\n")

    pieces = _split_by_lines(section.text, 60, 20)  # small windows: many boundaries

    assert len(pieces) > 3
    assert all(line in rows for text, _ in pieces for line in text.split("\n"))
    assert {line for text, _ in pieces for line in text.split("\n")} == set(rows)  # nothing lost
    assert all(count == count_tokens(text) <= 60 for text, count in pieces)


def test_press_release_chunks_are_built_from_whole_lines():
    # Longer than one chunk: the statement's rows, told apart by a copy number.
    _, section = press_release_section(NVDA_RELEASE, "NVIDIA CORP")
    rows = [f"{line} (copy {n})" for n in range(3) for line in section.text.split("\n")]
    long = Section(PRESS_RELEASE_SECTION, "99.1", "h", "\n".join(rows))

    chunks = chunk_sections([long])

    assert len(chunks) > 1
    assert all(line in rows for c in chunks for line in c.text.split("\n"))
    assert all(c.token_count <= MAX_CHUNK_TOKENS for c in chunks)
    assert chunks[0].text.split("\n")[-1] in chunks[1].text.split("\n")  # whole-line overlap


def test_a_slide_with_no_rows_is_still_cut_by_words_with_overlap():
    _, section = press_release_section(TSLA_SLIDE, "Tesla, Inc.")
    assert "\n" not in section.text  # one blob: there is no row to keep

    chunks = chunk_sections([section])

    assert len(chunks) > 1
    assert all(c.token_count <= MAX_CHUNK_TOKENS and c.text in section.text for c in chunks)
    assert any("Total revenues 28,095 24,901 22,387 28,236 28,046" in c.text for c in chunks)
