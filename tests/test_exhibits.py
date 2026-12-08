"""Earnings press releases (8-K Exhibit 99.1): finding one in a filing index and
fetching it. No database; HTTP is faked. The three index pages are real,
recorded from sec.gov: one lists a 99.1, one a 99.1 and a 99.2, one neither.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import pytest

from filingsage.connectors.edgar import (
    EdgarClient,
    EdgarConnector,
    find_press_release,
    wants_press_release,
)
from filingsage.connectors.models import FilingRef

FIXTURES = Path(__file__).parent / "fixtures" / "exhibits"
WITH_99_1 = (FIXTURES / "tsla_8k_index_with_99_1.htm").read_text()
WITH_99_1_AND_99_2 = (FIXTURES / "jpm_8k_index_with_99_1_and_99_2.htm").read_text()
WITHOUT_99_1 = (FIXTURES / "aapl_8k_index_without_99_1.htm").read_text()
TSLA_SLIDE = (FIXTURES / "tsla_ex99_1_slide.htm").read_text()


@pytest.mark.parametrize(("form", "items", "wanted"), [
    ("8-K", "2.02,9.01", True),
    ("8-K", "1.01,2.02,8.01,9.01", True),
    ("8-K", "5.02,9.01", False),
    ("8-K", "", False),
    ("8-K", None, False),
    ("10-Q", "2.02", False),
])
def test_only_earnings_8ks_are_wanted(form, items, wanted):
    assert wants_press_release(form, items) is wanted


def test_the_exhibit_path_is_read_from_the_index():
    assert find_press_release(WITH_99_1) == (
        "/Archives/edgar/data/1318605/000162828026066738/exhibit9914.htm"
    )


def test_99_1_is_chosen_over_99_2():
    assert find_press_release(WITH_99_1_AND_99_2).endswith("/a3q26erfexhibit991narrative.htm")


def test_an_index_without_a_99_1_gives_none():
    assert find_press_release(WITHOUT_99_1) is None


def _index(href: str, kind: str = "EX-99.1") -> str:
    return (f'<table class="tableFile"><tr><td>2</td><td>x</td><td><a href="{href}">f</a></td>'
            f"<td>{kind}</td><td>1</td></tr></table>")


def test_link_variants():
    path = "/Archives/edgar/data/1/2/a.htm"
    assert find_press_release(_index(f"/ix?doc={path}")) == path
    assert find_press_release(_index(path, "EX-99.01")) == path
    assert find_press_release(_index("/Archives/edgar/data/1/2/a.pdf")) is None  # not text
    assert find_press_release(_index("https://elsewhere.test/a.htm")) is None


# --- fetching ----------------------------------------------------------------

REF = FilingRef(
    cik=1318605, ticker="TSLA", company="Tesla, Inc.",
    accession_number="0001628280-26-066738", form_type="8-K",
    filed_at=date(2026, 10, 21), primary_document="tsla-20261021.htm", items="2.02,9.01",
)


class Archive:
    def __init__(self, index: str):
        self.requests: list[httpx.Request] = []
        self._index = index

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if str(request.url).endswith("-index.htm"):
            return httpx.Response(200, text=self._index)
        if str(request.url).endswith("/exhibit9914.htm"):
            return httpx.Response(200, text=TSLA_SLIDE)
        return httpx.Response(404)


def _connector(tmp_path, archive: Archive) -> EdgarConnector:
    client = EdgarClient(
        contact_email="arya@test.dev", max_per_second=10_000,
        transport=httpx.MockTransport(archive), sleep=lambda _: None,
    )
    return EdgarConnector(client, bronze_dir=tmp_path)


def test_the_exhibit_lands_in_bronze_beside_the_filing_and_is_fetched_once(tmp_path):
    archive = Archive(WITH_99_1)
    connector = _connector(tmp_path, archive)

    path = connector.fetch_press_release(REF)

    assert path == connector.bronze_path(REF).parent / "exhibit9914.htm"
    assert path.read_text() == TSLA_SLIDE
    assert [str(r.url).rsplit("/", 1)[-1] for r in archive.requests] == [
        "0001628280-26-066738-index.htm", "exhibit9914.htm",
    ]
    assert all("arya@test.dev" in r.headers["User-Agent"] for r in archive.requests)

    assert connector.fetch_press_release(REF) == path
    assert len(archive.requests) == 2  # already in bronze: no request


def test_a_filing_whose_index_lists_no_99_1_is_asked_about_once(tmp_path):
    archive = Archive(WITHOUT_99_1)
    connector = _connector(tmp_path, archive)

    assert connector.fetch_press_release(REF) is None
    assert connector.fetch_press_release(REF) is None
    assert len(archive.requests) == 1
