"""Hybrid retrieval tests — qdrant-client's in-memory mode, real FastEmbed
models (same philosophy as test_embedding.py/test_vector_store.py: a mocked
embedder would prove nothing about whether dense/sparse/fusion actually
rank the way the whole design depends on them ranking). Never the real
Qdrant Cloud cluster.
"""

from __future__ import annotations

from datetime import date

import pytest
from qdrant_client import QdrantClient, models

from filingsage.gold.embedding import embed_texts
from filingsage.gold.retrieval import COVER_MAX_CHARS, is_cover_text, search
from filingsage.gold.vector_store import (
    COLLECTION_NAME,
    DENSE_VECTOR_NAME,
    SPARSE_VECTOR_NAME,
    ensure_collection,
)


def _seed(client: QdrantClient, chunks: list[dict]) -> None:
    ensure_collection(client)
    texts = [c["text"] for c in chunks]
    dense_vectors, sparse_vectors = embed_texts(texts)
    points = []
    for chunk, dense, sparse in zip(chunks, dense_vectors, sparse_vectors, strict=True):
        points.append(
            models.PointStruct(
                id=chunk["chunk_id"],
                vector={
                    DENSE_VECTOR_NAME: dense,
                    SPARSE_VECTOR_NAME: models.SparseVector(
                        indices=sparse.indices, values=sparse.values
                    ),
                },
                payload={
                    "cik": chunk.get("cik", 1),
                    "ticker": chunk["ticker"],
                    "form_type": chunk["form_type"],
                    "filed_at": chunk["filed_at"].isoformat(),
                    "section": chunk.get("section", "other_events"),
                    "seq": chunk.get("seq", 0),
                    "accession_number": chunk["accession_number"],
                    "chunk_id": chunk["chunk_id"],
                    "text": chunk["text"],
                },
            )
        )
    client.upsert(collection_name=COLLECTION_NAME, points=points)


def test_dense_ranks_semantically_close_chunk_with_zero_shared_keywords():
    client = QdrantClient(":memory:")
    _seed(
        client,
        [
            {
                "chunk_id": 1,
                "ticker": "AAPL",
                "form_type": "10-K",
                "filed_at": date(2026, 1, 1),
                "accession_number": "acc-1",
                # Paraphrase of the query below with essentially no
                # overlapping vocabulary.
                "text": "Automobile manufacturing output declined due to a component shortage.",
            },
            {
                "chunk_id": 2,
                "ticker": "AAPL",
                "form_type": "10-K",
                "filed_at": date(2026, 1, 1),
                "accession_number": "acc-2",
                "text": "The board declared a quarterly cash dividend payable to shareholders of record.",
            },
        ],
    )

    query = "vehicle production fell because chips remain scarce"
    assert not (set(query.lower().split()) & set(
        "Automobile manufacturing output declined due to a component shortage.".lower().split()
    ))

    results = search(query, limit=10, client=client)

    assert results
    assert results[0].chunk_id == 1


def test_sparse_ranks_exact_rare_term_match_above_semantic_distractor():
    client = QdrantClient(":memory:")
    _seed(
        client,
        [
            {
                "chunk_id": 10,
                "ticker": "TSLA",
                "form_type": "10-Q",
                "filed_at": date(2026, 1, 1),
                "accession_number": "acc-10",
                # Contains the exact rare figure, but is NOT conceptually
                # about impairment — a dense-only search would have no
                # semantic reason to favor this over chunk 11.
                "text": (
                    "Miscellaneous administrative adjustments were recorded, "
                    "including a $47.3 million reclassification between "
                    "accounts, as part of routine year-end procedures."
                ),
            },
            {
                "chunk_id": 11,
                "ticker": "TSLA",
                "form_type": "10-Q",
                "filed_at": date(2026, 1, 1),
                "accession_number": "acc-11",
                # Topically about impairment charges (semantically closer
                # to the query's subject) but never states the figure.
                "text": (
                    "The Company recorded a significant impairment charge "
                    "during the fourth quarter related to a decline in the "
                    "fair value of long-lived assets, reflecting adverse "
                    "market conditions in the segment."
                ),
            },
        ],
    )

    results = search("$47.3 million impairment charge", limit=10, client=client)

    assert results
    assert results[0].chunk_id == 10


def test_ticker_filter_excludes_other_tickers():
    client = QdrantClient(":memory:")
    _seed(
        client,
        [
            {
                "chunk_id": 20,
                "ticker": "GOOGL",
                "form_type": "10-K",
                "filed_at": date(2026, 1, 1),
                "accession_number": "acc-20",
                "text": "Advertising revenue increased due to growth in search and cloud.",
            },
            {
                "chunk_id": 21,
                "ticker": "TSLA",
                "form_type": "10-K",
                "filed_at": date(2026, 1, 1),
                "accession_number": "acc-21",
                "text": "Advertising revenue increased due to growth in search and cloud.",
            },
        ],
    )

    results = search("advertising revenue growth", ticker="GOOGL", limit=10, client=client)

    assert results
    assert all(r.ticker == "GOOGL" for r in results)
    assert 21 not in {r.chunk_id for r in results}


def test_since_filter_excludes_earlier_filings():
    client = QdrantClient(":memory:")
    _seed(
        client,
        [
            {
                "chunk_id": 30,
                "ticker": "MSFT",
                "form_type": "10-K",
                "filed_at": date(2025, 1, 1),
                "accession_number": "acc-30",
                "text": "Operating margin expanded due to disciplined cost management.",
            },
            {
                "chunk_id": 31,
                "ticker": "MSFT",
                "form_type": "10-K",
                "filed_at": date(2026, 6, 1),
                "accession_number": "acc-31",
                "text": "Operating margin expanded due to disciplined cost management.",
            },
        ],
    )

    results = search(
        "operating margin expansion", since=date(2026, 1, 1), limit=10, client=client
    )

    assert results
    assert all(r.filed_at >= date(2026, 1, 1) for r in results)
    assert 30 not in {r.chunk_id for r in results}


def test_limit_is_respected():
    client = QdrantClient(":memory:")
    _seed(
        client,
        [
            {
                "chunk_id": 100 + i,
                "ticker": "NVDA",
                "form_type": "8-K",
                "filed_at": date(2026, 1, 1),
                "accession_number": f"acc-{100 + i}",
                "text": f"Data center revenue update number {i} for the reporting period.",
            }
            for i in range(8)
        ],
    )

    results = search("data center revenue update", limit=5, client=client)

    assert len(results) <= 5


POINTER = ("On October 21, 2026, Tesla released its financial results for the quarter ended "
           "September 30, 2026. The full text is attached hereto as Exhibit 99.1.")
EXHIBIT_LIST = ("(d) Exhibits.\n99.1\nTesla, Inc. Third Quarter Update.\n4.2\nForm of 4.100% "
                "Notes due 2029\nSIGNATURES")
HEADLINE = ("JPMorganChase reported third quarter net income of $15.3 billion. A copy of the "
            "earnings release is attached hereto as Exhibit 99.1.")


@pytest.mark.parametrize(("form", "section", "text", "cover"), [
    ("8-K", "results_of_operations", POINTER, True),
    ("8-K", "financial_statements_exhibits", EXHIBIT_LIST, True),  # coupon rates are not results
    ("8-K", "results_of_operations", HEADLINE, False),  # states a figure
    ("8-K", "officer_changes", "The offer letter is filed as Exhibit 10.1.", False),
    ("8-K", "press_release", "Revenue of $115.8 billion. Exhibit 99.1", False),
    ("8-K", "financial_statements_exhibits", EXHIBIT_LIST * 30, False),  # too long to be a list
    ("10-K", "financial_statements_exhibits", EXHIBIT_LIST, False),
    ("10-Q", "results_of_operations", POINTER, False),
], ids=["pointer", "list", "headline", "other-item", "release", "long", "10-K", "10-Q"])
def test_which_passages_count_as_8k_cover_text(form, section, text, cover):
    assert len(EXHIBIT_LIST * 30) >= COVER_MAX_CHARS > len(EXHIBIT_LIST)
    assert is_cover_text(form, section, text) is cover


def test_search_drops_8k_cover_text_and_keeps_the_same_words_in_a_10q():
    client = QdrantClient(":memory:")
    base = {"ticker": "TSLA", "filed_at": date(2026, 10, 21)}
    _seed(client, [
        {**base, "chunk_id": 1, "form_type": "8-K", "section": "results_of_operations",
         "accession_number": "a", "text": POINTER},
        {**base, "chunk_id": 2, "form_type": "8-K", "section": "press_release",
         "accession_number": "a", "text": "Total revenues 28,095 24,901 28,046"},
        {**base, "chunk_id": 3, "form_type": "10-Q", "section": "results_of_operations",
         "accession_number": "b", "text": POINTER},
    ])

    found = {r.chunk_id for r in search("financial results for the quarter", client=client)}

    assert found == {2, 3}
