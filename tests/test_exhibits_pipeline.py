"""Press releases through the pipeline, the backfill and the citation link:
real Postgres (testcontainers), fake EDGAR, in-memory Qdrant, fixed vectors.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from qdrant_client import QdrantClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from testcontainers.postgres import PostgresContainer

import filingsage.db.session as db_session
import filingsage.gold.vector_store as vector_store
from filingsage import cli
from filingsage.connectors.edgar import EdgarClient, EdgarConnector
from filingsage.db import queries
from filingsage.db.models import Chunk, Company, Event, Filing, FilingStatus
from filingsage.gold.embedding import DENSE_VECTOR_SIZE, SparseVector
from filingsage.worker import exhibits, rebuild, recovery, tasks

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parent / "fixtures" / "exhibits"
INDEX = (FIXTURES / "tsla_8k_index_with_99_1.htm").read_text()
INDEX_WITHOUT = (FIXTURES / "aapl_8k_index_without_99_1.htm").read_text()
RELEASE = (FIXTURES / "nvda_ex99_1_income_statement.htm").read_text()
COVER = ("<html><body><p>Item 2.02. Results of Operations.</p><p>On October 21, 2026, "
         "Acme released its results. A copy is attached as Exhibit 99.1.</p></body></html>")
ACC = "0000900001-26-000001"


class Edgar:
    """Serves the primary document, the filing index and the exhibit.
    `exhibit_failures` are served first for the exhibit, in order."""

    def __init__(self, index: str = INDEX, exhibit_failures=()):
        self.index = index
        self.exhibit_failures = list(exhibit_failures)
        self.names: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        name = str(request.url).rsplit("/", 1)[-1]
        self.names.append(name)
        if name.endswith("-index.htm"):
            return httpx.Response(200, text=self.index)
        if name == "exhibit9914.htm":
            if self.exhibit_failures:
                failure = self.exhibit_failures.pop(0)
                if isinstance(failure, Exception):
                    raise failure
                return failure
            return httpx.Response(200, text=RELEASE)
        return httpx.Response(200, text=COVER)


@pytest.fixture(scope="module")
def engine():
    with PostgresContainer("postgres:16-alpine", driver="psycopg") as pg:
        url = pg.get_connection_url()
        cfg = Config("alembic.ini")
        cfg.set_main_option("sqlalchemy.url", url)
        command.upgrade(cfg, "head")
        yield create_engine(url)


@pytest.fixture
def wire(engine, monkeypatch, tmp_path):
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE events, chunks, filings, companies RESTART IDENTITY CASCADE"))
    monkeypatch.setattr(db_session, "_engine", engine)
    monkeypatch.setattr(
        db_session, "_session_factory", sessionmaker(bind=engine, expire_on_commit=False)
    )
    qdrant = QdrantClient(":memory:")
    monkeypatch.setattr(vector_store, "get_client", lambda: qdrant)
    monkeypatch.setattr(vector_store, "embed_texts", lambda texts: (
        [[0.1] * DENSE_VECTOR_SIZE for _ in texts],
        [SparseVector(indices=[1], values=[1.0]) for _ in texts],
    ))
    monkeypatch.setattr(tasks, "get_settings", lambda: type("S", (), {"data_dir": tmp_path})())
    monkeypatch.setattr(rebuild, "get_settings", lambda: type("S", (), {"data_dir": tmp_path})())
    monkeypatch.setattr(tasks.celery_app.conf, "task_always_eager", True)
    monkeypatch.setattr(tasks.celery_app.conf, "task_eager_propagates", True)

    def _wire(edgar: Edgar) -> Edgar:
        client = EdgarClient(
            contact_email="arya@test.dev", max_per_second=10_000,
            transport=httpx.MockTransport(edgar), sleep=lambda _: None,
        )
        connector = EdgarConnector(client, bronze_dir=tmp_path / "bronze")
        monkeypatch.setattr(tasks, "_connector", lambda: connector)
        return edgar

    return _wire


def _add_filing(accession: str = ACC, *, items: str = "2.02,9.01", form: str = "8-K",
                status: str = FilingStatus.DISCOVERED.value, bronze: Path | None = None) -> None:
    with db_session.session_scope() as session:
        if session.get(Company, 900001) is None:
            session.add(Company(cik=900001, ticker="ACME", name="Acme Corp"))
            session.flush()
        key = None
        if bronze is not None:
            path = bronze / "bronze" / "filings" / accession / "a.htm"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(COVER)
            key = str(path)
        session.add(Filing(
            cik=900001, accession_no=accession, form_type=form, filed_at=date(2026, 10, 21),
            primary_document="a.htm", items=items, status=status, r2_bronze_key=key,
        ))


def _filing(accession: str = ACC) -> Filing:
    with db_session.session_scope() as session:
        return session.scalar(select(Filing).where(Filing.accession_no == accession))


def _events(event_type: str) -> list[dict]:
    with db_session.session_scope() as session:
        return [e.payload_json for e in
                session.scalars(select(Event).where(Event.type == event_type).order_by(Event.id))]


def _sections() -> dict[str, list[int]]:
    with db_session.session_scope() as session:
        out: dict[str, list[int]] = {}
        for chunk in session.scalars(select(Chunk).order_by(Chunk.seq)):
            out.setdefault(chunk.section, []).append(chunk.id)
        return out


def test_an_earnings_8k_is_indexed_with_its_press_release_and_cites_the_exhibit(wire):
    wire(Edgar())
    _add_filing()

    tasks.fetch_filing.delay(ACC)

    filing = _filing()
    assert filing.status == FilingStatus.EMBEDDED.value
    assert filing.exhibit_document == "exhibit9914.htm"
    assert _events("filing.fetched")[0]["exhibit"] == "exhibit9914.htm"
    assert _events("filing.parsed")[0]["press_release_chars"] > 0
    sections = _sections()
    assert set(sections) == {"results_of_operations", "press_release"}

    ids = [sections["results_of_operations"][0], sections["press_release"][0]]
    with db_session.session_scope() as session:
        cover, release = queries.get_citations(session, ids)
    assert cover.edgar_url.endswith("/900001/000090000126000001/a.htm")
    assert release.edgar_url.endswith("/900001/000090000126000001/exhibit9914.htm")


def test_other_8ks_ask_for_no_index(wire):
    edgar = wire(Edgar())
    _add_filing(items="5.02,9.01")

    tasks.fetch_filing.delay(ACC)

    assert edgar.names == ["a.htm"]
    assert _filing().exhibit_document is None


def test_an_exhibit_that_cannot_be_fetched_fails_the_fetch_step(wire):
    wire(Edgar(exhibit_failures=[httpx.Response(404)]))
    _add_filing()

    with pytest.raises(httpx.HTTPStatusError):
        tasks.fetch_filing.delay(ACC)

    assert _filing().status == FilingStatus.DISCOVERED.value
    [failure] = _events("filing.failed")
    assert failure["step"] == "fetch"


def test_backfill_fetches_once_retries_and_records_a_final_failure(wire, tmp_path):
    edgar = wire(Edgar(exhibit_failures=[httpx.ConnectError("down")]))
    _add_filing(status=FilingStatus.EMBEDDED.value, bronze=tmp_path)
    _add_filing("0000900001-26-000002", items="5.02", status=FilingStatus.EMBEDDED.value,
                bronze=tmp_path)  # not an earnings 8-K
    slept: list[float] = []

    candidates = exhibits.plan_backfill(["acme"])
    report = exhibits.backfill(candidates, sleep=slept.append)

    assert [c.accession_no for c in candidates] == [ACC]
    assert (report.fetched, report.failed) == ([ACC], [])
    assert len(slept) == 1  # one transient error, one backoff
    assert _filing().exhibit_document == "exhibit9914.htm"
    assert _events("filing.exhibit_fetched")[0]["document"] == "exhibit9914.htm"

    requests = len(edgar.names)
    assert exhibits.backfill(candidates, sleep=slept.append).present == [ACC]
    assert len(edgar.names) == requests

    _add_filing("0000900001-26-000003", status=FilingStatus.EMBEDDED.value, bronze=tmp_path)
    edgar.exhibit_failures = [httpx.Response(404)]
    report = exhibits.backfill(exhibits.plan_backfill(), sleep=slept.append)
    assert [acc for acc, _ in report.failed] == ["0000900001-26-000003"]
    assert report.present == [ACC]
    assert _events("filing.failed")[-1] == {
        "step": "exhibit", "attempts": 1, "error": _events("filing.failed")[-1]["error"],
    }


def test_backfill_counts_a_filing_with_no_99_1(wire, tmp_path):
    wire(Edgar(index=INDEX_WITHOUT))
    _add_filing(status=FilingStatus.EMBEDDED.value, bronze=tmp_path)

    report = exhibits.backfill(exhibits.plan_backfill())

    assert report.none_listed == [ACC]
    assert _filing().exhibit_document is None


def test_rebuild_can_be_limited_to_filings_with_an_exhibit(wire, tmp_path, capsys):
    wire(Edgar())
    _add_filing(status=FilingStatus.EMBEDDED.value, bronze=tmp_path)
    _add_filing("0000900001-26-000002", items="5.02", status=FilingStatus.EMBEDDED.value,
                bronze=tmp_path)
    cli.main(["backfill-exhibits", "--tickers", "ACME"])
    assert "Fetched 1, already there 0" in capsys.readouterr().out

    targets = rebuild.plan_rebuild(with_exhibit=True)
    assert [t.accession_no for t in targets] == [ACC]
    report = rebuild.rebuild(targets)

    assert report.rebuilt == [ACC]
    assert "press_release" in _sections()


def test_a_lost_exhibit_file_counts_as_missing_bronze(wire, tmp_path):
    wire(Edgar())
    _add_filing(status=FilingStatus.FETCHED.value, bronze=tmp_path)
    exhibits.backfill(exhibits.plan_backfill())
    assert recovery._missing_input(_filing()) is None

    tasks.exhibit_path(_filing()).unlink()

    assert recovery._missing_input(_filing()) == "bronze missing on disk"
    assert [t.bronze_present for t in rebuild.plan_rebuild(with_exhibit=True)] in ([], [False])
