"""Core schema, spec §4: companies, filings, events, chunks, financial facts
(auth tables land with roadmap L7).

Schema-as-code: this metadata is the single source of truth; Alembic
autogenerates migrations by diffing against it.
"""

from __future__ import annotations

import enum
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# JSONB on Postgres (binary, indexable); plain JSON elsewhere (e.g. a quick
# sqlite smoke test). One model, per-dialect storage.
PortableJSON = JSON().with_variant(JSONB(), "postgresql")

# BIGSERIAL on Postgres; plain INTEGER on sqlite, whose autoincrement only
# works on INTEGER PRIMARY KEY. Same model, correct DDL per dialect.
BigIntPK = BigInteger().with_variant(Integer(), "sqlite")


class Base(DeclarativeBase):
    pass


class FilingStatus(str, enum.Enum):
    """Stored as strings, validated in code — not a Postgres ENUM.

    PG enums make every new status a DDL migration; a String column with
    code-level validation keeps the pipeline's vocabulary cheap to evolve.
    """

    DISCOVERED = "discovered"
    FETCHED = "fetched"
    PARSED = "parsed"
    QUARANTINED = "quarantined"
    EMBEDDED = "embedded"


class Company(Base):
    __tablename__ = "companies"

    cik: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    ticker: Mapped[str] = mapped_column(String(12), unique=True, index=True)
    name: Mapped[str] = mapped_column(Text)
    # SEC's SIC industry description (e.g. "Electronic Computers"), from the
    # submissions API — the closest thing EDGAR has to a sector.
    sector: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Fiscal year end as EDGAR reports it, MMDD ("0927" = late September).
    fiscal_year_end: Mapped[str | None] = mapped_column(String(4), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # When financial_facts were last rebuilt from XBRL; null = never.
    financials_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Headline numbers for the companies overview, precomputed by
    # refresh_company from the facts it stores (financials/overview.py).
    overview: Mapped[dict | None] = mapped_column(PortableJSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Filing(Base):
    __tablename__ = "filings"

    id: Mapped[int] = mapped_column(primary_key=True)
    cik: Mapped[int] = mapped_column(ForeignKey("companies.cik"), index=True)
    accession_no: Mapped[str] = mapped_column(String(25), unique=True, index=True)
    form_type: Mapped[str] = mapped_column(String(10), index=True)
    filed_at: Mapped[date] = mapped_column(Date, index=True)
    primary_document: Mapped[str] = mapped_column(Text)
    r2_bronze_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    r2_silver_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    # File name of the earnings press release (Exhibit 99.1) held in bronze
    # beside the primary document; null when the filing has none (decision #44).
    exhibit_document: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 8-K item codes as EDGAR lists them ("2.02,9.01") — what kind of event
    # the filing reports. Null for 10-K/10-Q and for filings discovered
    # before this column existed (backfilled by refresh_company).
    items: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default=FilingStatus.DISCOVERED.value, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Chunk(Base):
    """Gold-layer retrieval unit: one ~512-token slice of a filing section.

    `qdrant_point_id` stays null until increment 2 (embeddings) — this table
    lands one increment ahead of the embedder so chunking can be built and
    tested in isolation, with persistence idempotent the same way the rest
    of the pipeline is (`filing_id, seq` unique — re-chunking a filing is a
    no-op, not a duplicate row).
    """

    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    filing_id: Mapped[int] = mapped_column(ForeignKey("filings.id"), index=True)
    section: Mapped[str] = mapped_column(String(32))
    seq: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64), index=True)
    qdrant_point_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    char_count: Mapped[int] = mapped_column(Integer)
    token_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (UniqueConstraint("filing_id", "seq", name="uq_chunks_filing_id_seq"),)


class Event(Base):
    """Append-only audit trail; every pipeline step writes one row (spec §3)."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    type: Mapped[str] = mapped_column(String(64), index=True)
    entity_id: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

class FinancialFact(Base):
    """One reported (or derived) number from a company's XBRL financial data.

    Rebuilt wholesale per company from SEC's companyfacts API by
    financials/xbrl.py — never edited in place — so this table is a
    re-derivable cache in the same spirit as bronze/silver: the SEC is the
    source of truth.

    period is "quarter" or "annual" for flow metrics (revenue, net income,
    cash flow; start..end is the reporting period) and "instant" for balance
    sheet metrics (cash, debt; start is null, end is the balance-sheet date).
    derived=True marks a quarter we computed rather than read — e.g. Q4 =
    full year minus Q1-Q3, because companies report Q4 only inside the 10-K.
    """

    __tablename__ = "financial_facts"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    cik: Mapped[int] = mapped_column(ForeignKey("companies.cik"), index=True)
    metric: Mapped[str] = mapped_column(String(48))
    period: Mapped[str] = mapped_column(String(8))
    start: Mapped[date | None] = mapped_column(Date, nullable=True)
    end: Mapped[date] = mapped_column(Date)
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(16))
    derived: Mapped[bool] = mapped_column(Boolean, default=False)
    concept: Mapped[str] = mapped_column(String(128))
    accession_no: Mapped[str | None] = mapped_column(String(25), nullable=True)
    filed: Mapped[date | None] = mapped_column(Date, nullable=True)

    __table_args__ = (
        UniqueConstraint("cik", "metric", "period", "end", name="uq_financial_facts_period"),
    )
