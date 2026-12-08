"""`cli rebuild` (worker/rebuild.py): real Postgres (testcontainers), real
bronze files, in-memory Qdrant. The embedding models are replaced with fixed
tiny vectors — what's under test is which rows and points exist afterwards,
not what the vectors mean.
"""

from __future__ import annotations

from datetime import date

import pytest
from alembic import command
from alembic.config import Config
from qdrant_client import QdrantClient, models
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from testcontainers.postgres import PostgresContainer

import filingsage.db.session as db_session
import filingsage.gold.vector_store as vector_store
from filingsage import cli
from filingsage.db.models import Chunk, Company, Event, Filing, FilingStatus
from filingsage.gold.embedding import DENSE_VECTOR_SIZE, SparseVector
from filingsage.worker import rebuild as rb
from filingsage.worker import tasks

pytestmark = pytest.mark.integration

PARAGRAPH = "Our markets change quickly and the competitors in them are large and well funded. "


def _html(sections: int, footer: bool = True) -> str:
    """An 8-K with `sections` items, each followed by Acme's page footer."""
    parts = []
    for n in range(1, sections + 1):
        parts.append(f"<p>Item {n}.01. Disclosure {n}.</p><p>{PARAGRAPH}Number {n}.</p>")
        if footer:
            parts.append(f"<p>Acme Corp | 2025 Form 10-K | {n}</p>")
    return f"<html><body>{''.join(parts)}</body></html>"


@pytest.fixture(scope="module")
def engine():
    with PostgresContainer("postgres:16-alpine", driver="psycopg") as pg:
        url = pg.get_connection_url()
        cfg = Config("alembic.ini")
        cfg.set_main_option("sqlalchemy.url", url)
        command.upgrade(cfg, "head")
        yield create_engine(url)


@pytest.fixture
def qdrant(engine, monkeypatch, tmp_path) -> QdrantClient:
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE events, chunks, filings, companies RESTART IDENTITY CASCADE"))
    monkeypatch.setattr(db_session, "_engine", engine)
    monkeypatch.setattr(
        db_session, "_session_factory", sessionmaker(bind=engine, expire_on_commit=False)
    )
    client = QdrantClient(":memory:")
    monkeypatch.setattr(vector_store, "get_client", lambda: client)
    monkeypatch.setattr(vector_store, "embed_texts", lambda texts: (
        [[1.0] + [0.0] * (DENSE_VECTOR_SIZE - 1)] * len(texts),
        [SparseVector(indices=[1], values=[1.0])] * len(texts),
    ))
    settings = type("S", (), {"data_dir": tmp_path / "data"})()
    monkeypatch.setattr(rb, "get_settings", lambda: settings)
    with db_session.session_scope() as s:
        s.add(Company(cik=1, ticker="ACME", name="Acme Corp"))
        s.add(Company(cik=2, ticker="OTHR", name="Other Co"))
    return client


def _seed(tmp_path, accession: str, *, sections: int, cik: int = 1,
          status: str = FilingStatus.DISCOVERED.value, footer: bool = True) -> None:
    bronze = tmp_path / f"{accession}.htm"
    bronze.write_text(_html(sections, footer))
    with db_session.session_scope() as s:
        s.add(Filing(cik=cik, accession_no=accession, form_type="8-K", filed_at=date(2026, 1, 2),
                     primary_document="a.htm", status=status, r2_bronze_key=str(bronze)))


def _points(client: QdrantClient, accession: str) -> list[dict]:
    found, _ = client.scroll(
        vector_store.COLLECTION_NAME, limit=100,
        scroll_filter=models.Filter(must=[models.FieldCondition(
            key="accession_number", match=models.MatchValue(value=accession))]),
    )
    return [p.payload for p in found]


def _state(accession: str) -> tuple[str, list[str]]:
    with db_session.session_scope() as s:
        filing = s.scalar(select(Filing).where(Filing.accession_no == accession))
        texts = s.scalars(
            select(Chunk.text).where(Chunk.filing_id == filing.id).order_by(Chunk.seq)
        ).all()
        return filing.status, list(texts)


def _rebuild(tickers=None, **kwargs):
    return rb.rebuild(rb.plan_rebuild(tickers), sleep=lambda _: None, **kwargs)


def test_rebuild_replaces_old_chunks_and_leaves_no_stale_points(qdrant, tmp_path):
    _seed(tmp_path, "acc-1", sections=5, status=FilingStatus.PARSED.value)
    _rebuild()
    assert len(_points(qdrant, "acc-1")) == 5
    # The document now yields fewer chunks (as when a parser change merges text).
    (tmp_path / "acc-1.htm").write_text(_html(2))

    report = _rebuild()

    status, texts = _state("acc-1")
    assert status == FilingStatus.EMBEDDED.value
    assert len(texts) == 2 and len(_points(qdrant, "acc-1")) == 2  # seqs 2-4 are gone
    assert (report.chunks_before, report.chunks_after) == (5, 2)


def test_rebuild_applies_the_current_parser_and_records_what_it_stripped(qdrant, tmp_path):
    _seed(tmp_path, "acc-1", sections=3, status=FilingStatus.PARSED.value)
    with db_session.session_scope() as s:  # a chunk as the old parser left it
        filing = s.scalar(select(Filing))
        filing.status = FilingStatus.EMBEDDED.value
        s.add(Chunk(filing_id=filing.id, section="item_1_01", seq=0, char_count=9, token_count=2,
                    text="Acme Corp | 2025 Form 10-K | 1", text_hash="old"))

    report = _rebuild()

    _, texts = _state("acc-1")
    assert texts and not any("Form 10-K |" in t for t in texts)
    assert all("Form 10-K |" not in p["text"] for p in _points(qdrant, "acc-1"))
    assert report.stripped["footers"] == 3
    with db_session.session_scope() as s:
        payload = s.scalar(select(Event).where(Event.type == "filing.parsed")).payload_json
    assert payload["rebuild"] is True and payload["boilerplate_stripped"] == 3


def test_running_it_twice_changes_nothing_the_second_time(qdrant, tmp_path):
    _seed(tmp_path, "acc-1", sections=3, status=FilingStatus.PARSED.value)
    _rebuild()
    first = (_state("acc-1"), sorted(p["seq"] for p in _points(qdrant, "acc-1")))

    _rebuild()

    assert (_state("acc-1"), sorted(p["seq"] for p in _points(qdrant, "acc-1"))) == first


def test_an_interrupted_rebuild_is_finished_by_running_it_again(qdrant, tmp_path, monkeypatch):
    _seed(tmp_path, "acc-1", sections=4, status=FilingStatus.PARSED.value)
    _rebuild()
    (tmp_path / "acc-1.htm").write_text(_html(2))

    real = rb.chunk_and_embed

    def interrupted(accession_no):
        raise KeyboardInterrupt

    monkeypatch.setattr(rb, "chunk_and_embed", interrupted)
    with pytest.raises(KeyboardInterrupt):
        _rebuild()
    status, texts = _state("acc-1")
    assert (status, texts) == (FilingStatus.PARSED.value, [])  # honest: not embedded

    monkeypatch.setattr(rb, "chunk_and_embed", real)
    _rebuild()

    status, texts = _state("acc-1")
    assert status == FilingStatus.EMBEDDED.value
    assert len(texts) == 2 and len(_points(qdrant, "acc-1")) == 2


def test_the_normal_embed_step_also_clears_stale_points(qdrant, tmp_path):
    """What the reconciler runs on an interrupted rebuild."""
    _seed(tmp_path, "acc-1", sections=4, status=FilingStatus.PARSED.value)
    _rebuild()
    (tmp_path / "acc-1.htm").write_text(_html(1))
    rb._reparse("acc-1")  # interrupted here: parsed, rows gone, 4 old points left

    tasks.chunk_and_embed("acc-1")

    assert len(_points(qdrant, "acc-1")) == 1


def test_one_bad_filing_does_not_stop_the_others_or_lose_its_index(qdrant, tmp_path):
    _seed(tmp_path, "acc-a", sections=2, status=FilingStatus.PARSED.value)
    _seed(tmp_path, "acc-b", sections=2, status=FilingStatus.PARSED.value)
    _rebuild()
    (tmp_path / "acc-a.htm").write_text("<html><body><p>no item headings</p></body></html>")
    _seed(tmp_path, "acc-c", sections=1, status=FilingStatus.PARSED.value)
    (tmp_path / "acc-c.htm").unlink()

    report = _rebuild()

    assert report.rebuilt == ["acc-b"]
    assert {acc for acc, _ in report.skipped} == {"acc-a", "acc-c"}
    status, texts = _state("acc-a")
    assert status == FilingStatus.EMBEDDED.value and len(texts) == 2  # kept what it had
    assert len(_points(qdrant, "acc-a")) == 2


def test_batches_pause_between_but_not_before_or_after(qdrant, tmp_path):
    for i in range(5):
        _seed(tmp_path, f"acc-{i}", sections=1, status=FilingStatus.PARSED.value)
    pauses: list[float] = []

    rb.rebuild(rb.plan_rebuild(), batch_size=2, batch_delay_seconds=20, sleep=pauses.append)

    assert pauses == [20, 20]  # batches of 2, 2, 1


def test_ticker_selection_and_in_flight_filings(qdrant, tmp_path):
    _seed(tmp_path, "acc-acme", sections=1, status=FilingStatus.PARSED.value)
    _seed(tmp_path, "acc-other", sections=1, cik=2, status=FilingStatus.PARSED.value)
    _seed(tmp_path, "acc-new", sections=1, status=FilingStatus.DISCOVERED.value)

    assert [t.accession_no for t in rb.plan_rebuild(["acme"])] == ["acc-acme"]
    assert {t.accession_no for t in rb.plan_rebuild()} == {"acc-acme", "acc-other"}
    with pytest.raises(ValueError, match="ZZZ"):
        rb.plan_rebuild(["ZZZ"])


def test_cli_dry_run_changes_nothing(qdrant, tmp_path, capsys):
    _seed(tmp_path, "acc-1", sections=2, status=FilingStatus.PARSED.value)

    cli.main(["rebuild", "--all", "--dry-run"])

    out = capsys.readouterr().out
    assert "1 filing(s) selected" in out and "Dry run: nothing changed." in out
    assert _state("acc-1") == (FilingStatus.PARSED.value, [])


def test_cli_needs_tickers_or_all():
    with pytest.raises(SystemExit):
        cli.main(["rebuild"])


def test_coverage_audit_reads_every_10k_and_10q_with_bronze(qdrant, tmp_path):
    _seed(tmp_path, "acc-8k", sections=2)  # 8-Ks aren't part of the audit
    _seed(tmp_path, "acc-10k", sections=2, status=FilingStatus.FETCHED.value)
    _seed(tmp_path, "acc-gone", sections=2, cik=2)
    with db_session.session_scope() as s:
        for acc in ("acc-10k", "acc-gone"):
            s.scalar(select(Filing).where(Filing.accession_no == acc)).form_type = "10-K"
    (tmp_path / "acc-gone.htm").unlink()

    results, absent = rb.coverage_of_bronze()

    assert [r.accession_no for r in results] == ["acc-10k"]  # fetched, not yet parsed: counted
    assert absent == ["acc-gone"]  # reported, not silently skipped
    assert rb.coverage_of_bronze(["OTHR"]) == ([], ["acc-gone"])
    with pytest.raises(ValueError, match="not tracked"):
        rb.coverage_of_bronze(["NOPE"])
