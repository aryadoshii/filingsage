"""strip_chunk_refs removes chunk ids from prose and nothing else."""

from __future__ import annotations

import json
from datetime import date

import pytest

import filingsage.gold.qa as qa
from filingsage.gold.retrieval import SearchResult
from filingsage.gold.sanitize import strip_chunk_refs


@pytest.mark.parametrize(("raw", "clean"), [
    # the shapes seen in real answers
    ("Competition is intense (chunk_id 15697, 15423).", "Competition is intense."),
    ("Competition is intense [chunk 15697].", "Competition is intense."),
    ("Competition is intense chunk_id: 15697.", "Competition is intense."),
    # variants of the same thing
    ("Rivals cut prices (chunk_id 1 and 2) and margins fall.", "Rivals cut prices and margins fall."),
    ("Rivals cut prices (chunk_ids: 1, 2, 3).", "Rivals cut prices."),
    ("Rivals cut prices (chunk_id=15697; chunk_id=15423).", "Rivals cut prices."),
    ("Rivals cut prices (chunk_id 1, chunk_id 2).", "Rivals cut prices."),
    ("Rivals cut prices [chunk_ids=[1, 2]].", "Rivals cut prices."),
    ("Rivals cut prices (see chunk 15697).", "Rivals cut prices."),
    ("Rivals cut prices (CHUNK_ID 15697).", "Rivals cut prices."),
    ("Rivals cut prices (chunks 1, 2).", "Rivals cut prices."),
    ("Rivals cut prices (chunk id 15697) and margins fall (chunk 12).", "Rivals cut prices and margins fall."),
    ("(chunk_id 15697) Rivals cut prices.", "Rivals cut prices."),
    # leftovers are tidied: no empty pair, no doubled space or comma
    ("Rivals cut prices ((chunk_id 15697)).", "Rivals cut prices."),
    ("Rivals cut prices, (chunk 1), and margins fall.", "Rivals cut prices, and margins fall."),
    ("Rivals  cut prices (chunk 1) and  margins fall.", "Rivals  cut prices and  margins fall."),
])
def test_chunk_references_are_removed(raw, clean):
    assert strip_chunk_refs(raw) == clean


@pytest.mark.parametrize("text", [
    "",
    "Revenue grew 12% to $391 billion.",
    "A chunk of cash flow came from operations.",              # the word, no number
    "Apple repurchased a chunk of its stock, about 15697 shares.",  # a number, no reference
    "The chunk 3 of the program was delayed.",                 # unbracketed, no 'id'
    "Capital expenditures (see Note 12) rose.",                # parenthesised number, no 'chunk'
    "Results (chunk of Q3) were mixed.",                       # bracketed 'chunk', no number
    "Items 1.01 and 2.02 [Item 9.01] were filed.",
    "Sales were $15,697 million (up 4%), and 15,423 units.",
    "The filing is on page [12] of the report.",
    "Chunky margins (about 10%) remain.",
    "  Spacing   is kept as it was.  ",                        # untouched text is returned exactly
])
def test_ordinary_text_is_returned_unchanged(text):
    assert strip_chunk_refs(text) == text


def test_the_cleaned_text_still_has_all_its_other_words():
    raw = "Intense competition (chunk_id 15697, 15423) pressures margins [chunk 15697]; prices fall."
    assert strip_chunk_refs(raw) == "Intense competition pressures margins; prices fall."


# --- through /qa ------------------------------------------------------------


def _result(chunk_id: int) -> SearchResult:
    return SearchResult(
        chunk_id=chunk_id, accession_number="acc", ticker="AAPL", form_type="10-K",
        filed_at=date(2026, 1, 1), section="risk_factors", text="Competition is intense.",
        fusion_score=0.8,
    )


def test_answer_and_claims_leave_qa_without_ids_and_the_citations_are_untouched(monkeypatch):
    monkeypatch.setattr(qa, "search", lambda *a, **k: [_result(15697), _result(15423)])
    raw = json.dumps({
        "answer": "Apple faces competition (chunk_id 15697, 15423). Prices fall [chunk 15697].",
        "claims": [
            {"text": "Rivals imitate features (chunk_id 15697).", "chunk_ids": [15697, 15423]},
            {"text": "Margins fall chunk_id: 15423", "chunk_ids": [15423]},
        ],
        "confidence": "high",
        "insufficient_evidence": False,
    })
    monkeypatch.setattr(qa, "_call_groq", lambda p: raw)

    answer = qa.answer_question("What are Apple's risks?")

    assert answer.answer == "Apple faces competition. Prices fall."
    assert [c.text for c in answer.claims] == ["Rivals imitate features.", "Margins fall"]
    assert [c.chunk_ids for c in answer.claims] == [[15697, 15423], [15423]]
    assert "chunk" not in answer.answer.lower()


def test_the_prompt_tells_the_model_ids_belong_only_in_chunk_ids():
    prompt = qa._build_prompt("q", [_result(1)])

    assert "ONLY in each claim's chunk_ids list" in prompt
    assert "never write a chunk id" in prompt
