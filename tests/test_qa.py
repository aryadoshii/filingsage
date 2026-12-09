"""Cited Q&A tests — search() and both LLM provider calls are mocked; no
real network, no real Qdrant, no real Groq/Gemini calls anywhere in this
file. test_zero_results_never_calls_llm and
test_score_below_floor_never_calls_llm are the most important tests here:
they're the "never bluff" guarantee, and they must make ZERO calls to
either provider to prove it.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from datetime import date
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from testcontainers.postgres import PostgresContainer

import filingsage.db.session as db_session
import filingsage.gold.qa as qa
from filingsage.db.models import Chunk as ChunkRow
from filingsage.db.models import Company, Filing
from filingsage.gold.retrieval import SearchResult


def _result(chunk_id: int, score: float, section: str = "risk_factors") -> SearchResult:
    return SearchResult(
        chunk_id=chunk_id,
        accession_number="acc-1",
        ticker="GOOGL",
        form_type="10-K",
        filed_at=date(2026, 1, 1),
        section=section,
        text="Some filing text discussing the matter at hand.",
        fusion_score=score,
    )


def test_zero_results_never_calls_llm(monkeypatch):
    monkeypatch.setattr(qa, "search", lambda *a, **k: [])
    calls: list[str] = []
    monkeypatch.setattr(qa, "_call_groq", lambda p: calls.append("groq") or "{}")
    monkeypatch.setattr(qa, "_call_gemini", lambda p: calls.append("gemini") or "{}")

    answer = qa.answer_question("What are the risks?")

    assert answer.insufficient_evidence is True
    assert answer.claims == []
    assert calls == []  # never touched an LLM


def test_score_below_floor_never_calls_llm(monkeypatch):
    monkeypatch.setattr(qa, "search", lambda *a, **k: [_result(1, qa.SCORE_FLOOR - 0.01)])
    calls: list[str] = []
    monkeypatch.setattr(qa, "_call_groq", lambda p: calls.append("groq") or "{}")
    monkeypatch.setattr(qa, "_call_gemini", lambda p: calls.append("gemini") or "{}")

    answer = qa.answer_question("What are the risks?")

    assert answer.insufficient_evidence is True
    assert calls == []


def test_normal_path_parses_answer_and_drops_hallucinated_citations(monkeypatch):
    results = [_result(1, 0.8), _result(2, 0.7)]
    monkeypatch.setattr(qa, "search", lambda *a, **k: results)

    raw = json.dumps({
        "answer": "The company faces competitive risk.",
        "claims": [
            {"text": "Competitive risk is disclosed.", "chunk_ids": [1]},
            {"text": "Hallucinated citation.", "chunk_ids": [999]},  # never retrieved
        ],
        "confidence": "high",
        "insufficient_evidence": False,
    })
    monkeypatch.setattr(qa, "_call_groq", lambda p: raw)

    def gemini_should_not_be_called(p):
        raise AssertionError("gemini should not be called when groq succeeds")

    monkeypatch.setattr(qa, "_call_gemini", gemini_should_not_be_called)

    answer = qa.answer_question("What are the risks?")

    assert answer.insufficient_evidence is False
    assert answer.confidence == "high"
    # the claim citing only a hallucinated chunk_id is dropped entirely
    assert len(answer.claims) == 1
    assert answer.claims[0].chunk_ids == [1]


def test_rerank_is_called_and_determines_what_reaches_the_llm_prompt(monkeypatch):
    """Proves the wiring, not just that rerank() itself works (test_rerank.py
    covers that): answer_question() must call rerank() with the real
    search() results and LLM_CONTEXT_TOP_N, and the LLM prompt must reflect
    rerank's OUTPUT, not the raw search() order — a chunk search() returned
    but rerank() dropped must never reach the prompt.
    """
    excluded = _result(1, 0.9)  # ranks first by fusion score...
    kept = _result(2, 0.5)  # ...but rerank() below "promotes" this one instead
    monkeypatch.setattr(qa, "search", lambda *a, **k: [excluded, kept])

    rerank_calls = []

    def fake_rerank(query, chunks, *, top_k):
        rerank_calls.append((query, chunks, top_k))
        return [kept]  # only the "promoted" chunk survives reranking

    monkeypatch.setattr(qa, "rerank", fake_rerank)

    captured_prompts = []

    def capturing_groq(prompt):
        captured_prompts.append(prompt)
        return json.dumps({
            "answer": "Answer grounded in the reranked chunk.",
            "claims": [{"text": "A claim.", "chunk_ids": [2]}],
            "confidence": "high",
            "insufficient_evidence": False,
        })

    monkeypatch.setattr(qa, "_call_groq", capturing_groq)

    answer = qa.answer_question("What are the risks?")

    assert len(rerank_calls) == 1
    called_query, called_chunks, called_top_k = rerank_calls[0]
    assert called_query == "What are the risks?"
    assert called_chunks == [excluded, kept]
    assert called_top_k == qa.LLM_CONTEXT_TOP_N

    assert len(captured_prompts) == 1
    assert f"chunk_id={kept.chunk_id}" in captured_prompts[0]
    assert f"chunk_id={excluded.chunk_id}" not in captured_prompts[0]
    assert answer.claims[0].chunk_ids == [2]


def test_malformed_json_retries_then_falls_through_to_model_unavailable(monkeypatch):
    monkeypatch.setattr(qa, "search", lambda *a, **k: [_result(1, 0.8)])
    calls = {"groq": 0, "gemini": 0}

    def bad_groq(prompt):
        calls["groq"] += 1
        return "not json at all"

    def bad_gemini(prompt):
        calls["gemini"] += 1
        return "also not json"

    monkeypatch.setattr(qa, "_call_groq", bad_groq)
    monkeypatch.setattr(qa, "_call_gemini", bad_gemini)

    answer = qa.answer_question("What are the risks?")

    # Nothing usable came back, so nothing is known about the evidence.
    assert answer.answer_status == "model_unavailable"
    assert calls["groq"] == 2  # one retry, same provider
    assert calls["gemini"] == 2  # falls through to gemini, retried there too


def test_provider_fallback_on_groq_failure(monkeypatch):
    monkeypatch.setattr(qa, "search", lambda *a, **k: [_result(1, 0.8)])

    def raising_groq(prompt):
        raise RuntimeError("simulated Groq outage")

    gemini_calls: list[str] = []

    def working_gemini(prompt):
        gemini_calls.append(prompt)
        return json.dumps({
            "answer": "Answered by Gemini.",
            "claims": [{"text": "A claim.", "chunk_ids": [1]}],
            "confidence": "medium",
            "insufficient_evidence": False,
        })

    monkeypatch.setattr(qa, "_call_groq", raising_groq)
    monkeypatch.setattr(qa, "_call_gemini", working_gemini)

    answer = qa.answer_question("What are the risks?")

    assert len(gemini_calls) == 1  # groq failure isn't retried — straight to gemini, once
    assert answer.answer == "Answered by Gemini."
    assert answer.confidence == "medium"
    assert answer.insufficient_evidence is False


@pytest.mark.integration
def _reply(answer: str, **extra) -> str:
    return json.dumps({"answer": answer, "claims": [], "confidence": "low", **extra})


def _fake_providers(monkeypatch, **replies: list[str | None]) -> list[str]:
    """Replace the provider list with fakes that hand out `replies` in order.
    Returns the log of which provider was called."""
    calls: list[str] = []

    def provider(name: str, queue: list[str | None]):
        def call(prompt: str) -> str | None:
            calls.append(name)
            return queue.pop(0)

        return name, call

    monkeypatch.setattr(qa, "_providers", lambda: [provider(n, q) for n, q in replies.items()])
    monkeypatch.setattr(qa, "search", lambda *a, **k: [_result(1, 0.8)])
    monkeypatch.setattr(qa, "rerank", lambda query, results, top_k: results)
    return calls


EMPTY_REPLIES = [
    pytest.param(_reply(""), id="empty-answer"),
    pytest.param(_reply("  \n\t "), id="whitespace-answer"),
    pytest.param(_reply("", insufficient_evidence=True), id="empty-and-insufficient"),
    pytest.param("", id="empty-body"),
    pytest.param(None, id="no-content"),
]


@pytest.mark.parametrize("empty", EMPTY_REPLIES)
def test_an_empty_answer_is_retried_on_the_same_provider(monkeypatch, empty):
    calls = _fake_providers(monkeypatch, first=[empty, _reply("Real answer.")], second=[])

    assert qa.answer_question("Risks?").answer == "Real answer."
    assert calls == ["first", "first"]


@pytest.mark.parametrize("empty", EMPTY_REPLIES)
def test_two_empty_answers_move_to_the_next_provider(monkeypatch, empty):
    calls = _fake_providers(monkeypatch, first=[empty, empty], second=[_reply("From fallback.")])

    assert qa.answer_question("Risks?").answer == "From fallback."
    assert calls == ["first", "first", "second"]


def test_if_every_reply_is_empty_the_answer_is_the_honest_fallback(monkeypatch):
    calls = _fake_providers(
        monkeypatch, first=[_reply(""), None], second=[_reply(" "), ""]
    )

    answer = qa.answer_question("Risks?")

    assert calls == ["first", "first", "second", "second"]
    assert answer.answer_status == "model_unavailable"
    assert answer.answer == qa._MODEL_UNAVAILABLE_MESSAGE


def test_resolve_citations_round_trips_a_real_chunk_id(monkeypatch):
    """The full round-trip a mocked test can't cover: a chunk_id that
    appears in a real Claim must actually resolve via resolve_citations()'s
    real query against a real chunks/filings/companies join — not just be
    among the ids that were retrieved (test_normal_path... above already
    covers that half). Real Postgres via testcontainers, real alembic
    migrations, same pattern as tests/test_pipeline.py.

    This is exactly the failure mode found running the CLI for real: a
    chunk_id can be completely genuine and still resolve to nothing if
    it's looked up against the wrong database. The second assertion below
    (a chunk_id with no matching row) encodes that as expected, documented
    behavior — resolve_citations() must never raise for it.
    """
    with PostgresContainer("postgres:16-alpine", driver="psycopg") as pg:
        url = pg.get_connection_url()
        cfg = Config("alembic.ini")
        cfg.set_main_option("sqlalchemy.url", url)
        command.upgrade(cfg, "head")
        engine = create_engine(url)

        monkeypatch.setattr(db_session, "_engine", engine)
        monkeypatch.setattr(
            db_session, "_session_factory", sessionmaker(bind=engine, expire_on_commit=False)
        )

        with db_session.session_scope() as session:
            session.add(Company(cik=999999, ticker="AAPL", name="Apple Inc."))
            filing = Filing(
                cik=999999, accession_no="acc-citation-test", form_type="10-K",
                filed_at=date(2026, 5, 1), primary_document="a.htm",
            )
            session.add(filing)
            session.flush()
            chunk = ChunkRow(
                filing_id=filing.id, section="risk_factors", seq=0,
                text="Competitive risk text.", text_hash="hash-1",
                char_count=22, token_count=5,
            )
            session.add(chunk)
            session.flush()
            real_chunk_id = chunk.id

        citations = qa.resolve_citations([real_chunk_id, 999_999_999])

        assert real_chunk_id in citations
        citation = citations[real_chunk_id]
        assert citation.ticker == "AAPL"
        assert citation.form_type == "10-K"
        assert citation.filed_at == date(2026, 5, 1)
        assert citation.section == "risk_factors"
        assert citation.accession_number == "acc-citation-test"

        # a genuine-looking id with no matching row: absent, not an error
        assert 999_999_999 not in citations


# --- recent-first retrieval with one widening retry -------------------------

_RECENT = date(2026, 6, 1)


def _run_scoped(monkeypatch, results_for, **kwargs):
    """Run answer_question with a fake search; return (dates searched, date
    reported as used, answer). The LLM is stubbed out."""
    calls: list = []
    used: list = []

    def fake_search(query, **k):
        calls.append(k["since"])
        return results_for(k["since"])

    monkeypatch.setattr(qa, "search", fake_search)
    monkeypatch.setattr(qa, "rerank", lambda query, results, top_k: results)
    monkeypatch.setattr(qa, "_generate", lambda prompt: qa.Answer(answer="ok", confidence="low"))
    answer = qa.answer_question("latest results?", on_searched=used.append, **kwargs)
    return calls, used, answer


def test_recent_filings_are_searched_first_and_enough_is_enough(monkeypatch):
    calls, used, answer = _run_scoped(
        monkeypatch, lambda since: [_result(1, 0.8)], prefer_since=_RECENT
    )
    assert calls == [_RECENT] and used == [_RECENT]
    assert answer.answer == "ok"


def test_nothing_recent_widens_exactly_once(monkeypatch):
    calls, used, answer = _run_scoped(
        monkeypatch, lambda since: [] if since else [_result(1, 0.8)], prefer_since=_RECENT
    )
    assert calls == [_RECENT, None] and used == [None]
    assert answer.answer == "ok"


def test_weak_recent_results_also_widen(monkeypatch):
    calls, _, _ = _run_scoped(
        monkeypatch,
        lambda since: [_result(1, qa.SCORE_FLOOR - 0.01 if since else 0.8)],
        prefer_since=_RECENT,
    )
    assert calls == [_RECENT, None]


def test_if_widening_finds_nothing_either_it_stops_with_insufficient_evidence(monkeypatch):
    calls, _, answer = _run_scoped(monkeypatch, lambda since: [], prefer_since=_RECENT)
    assert calls == [_RECENT, None]
    assert answer.insufficient_evidence


def test_an_explicit_date_filter_is_never_overridden(monkeypatch):
    asked = date(2025, 1, 1)
    calls, used, _ = _run_scoped(
        monkeypatch, lambda since: [], since=asked, prefer_since=_RECENT
    )
    assert calls == [asked] and used == [asked]


# --- model calls: time limit, status, no hanging -------------------------------

CAP = 0.2  # seconds; the real default is 30


@pytest.fixture
def release():
    """Lets a fake slow provider finish after the test, so no thread outlives it."""
    event = threading.Event()
    yield event
    event.set()


def _timed_providers(monkeypatch, release, **kinds: str) -> list[str]:
    """Fake providers by kind: "slow" never replies within the cap, "failing"
    raises, "good" answers. Returns the log of calls. No network."""
    calls: list[str] = []

    def provider(name: str, kind: str):
        def call(prompt: str) -> str | None:
            calls.append(name)
            if kind == "slow":
                release.wait(10)
                return _reply("Far too late.")
            if kind == "failing":
                raise ConnectionError("simulated outage")
            return _reply(f"From {name}.")

        return name, call

    monkeypatch.setattr(qa, "_providers", lambda: [provider(n, k) for n, k in kinds.items()])
    monkeypatch.setattr(qa, "_llm_timeout", lambda: CAP)
    monkeypatch.setattr(qa, "search", lambda *a, **k: [_result(1, 0.8)])
    monkeypatch.setattr(qa, "rerank", lambda query, results, top_k: results)
    return calls


def test_a_slow_provider_is_abandoned_for_the_next_one(monkeypatch, release):
    calls = _timed_providers(monkeypatch, release, first="slow", second="good")

    started = time.monotonic()
    answer = qa.answer_question("Risks?")

    assert time.monotonic() - started < CAP + 2  # waited about the cap, not for the slow call
    assert calls == ["first", "second"]  # a timeout is not retried on the same provider
    assert answer.answer == "From second."
    assert answer.answer_status == "answered"


def test_if_every_provider_is_slow_the_answer_is_model_unavailable_in_bounded_time(
    monkeypatch, release
):
    calls = _timed_providers(monkeypatch, release, first="slow", second="slow")

    started = time.monotonic()
    answer = qa.answer_question("Risks?")

    assert time.monotonic() - started < 2 * CAP + 2  # one cap per provider, then it stops
    assert calls == ["first", "second"]
    assert answer.answer_status == "model_unavailable"
    assert answer.answer == qa._MODEL_UNAVAILABLE_MESSAGE
    assert answer.claims == [] and answer.insufficient_evidence is False


@pytest.mark.parametrize("kinds", [
    pytest.param({"first": "failing", "second": "failing"}, id="both-fail"),
    pytest.param({"first": "failing", "second": "slow"}, id="fail-then-slow"),
    pytest.param({"first": "slow", "second": "failing"}, id="slow-then-fail"),
])
def test_errors_and_timeouts_end_in_model_unavailable(monkeypatch, release, kinds):
    _timed_providers(monkeypatch, release, **kinds)

    assert qa.answer_question("Risks?").answer_status == "model_unavailable"


def test_a_failing_provider_falls_through_to_a_good_one(monkeypatch, release):
    calls = _timed_providers(monkeypatch, release, first="failing", second="good")

    answer = qa.answer_question("Risks?")

    assert calls == ["first", "second"]
    assert (answer.answer, answer.answer_status) == ("From second.", "answered")


def test_the_status_tells_missing_evidence_from_a_missing_model(monkeypatch):
    monkeypatch.setattr(qa, "search", lambda *a, **k: [])
    assert qa.answer_question("Risks?").answer_status == "insufficient_evidence"

    claim = {"text": "x", "chunk_ids": [1]}
    _fake_providers(monkeypatch, first=[_reply("Part of it.", claims=[claim],
                                               insufficient_evidence=True)])
    partial = qa.answer_question("Risks?")
    assert (partial.answer_status, len(partial.claims)) == ("insufficient_evidence", 1)

    _fake_providers(monkeypatch, first=[_reply("Fine.", claims=[claim])])
    assert qa.answer_question("Risks?").answer_status == "answered"


def test_the_status_is_not_part_of_what_the_model_is_asked_to_fill():
    assert "answer_status" not in qa.ModelAnswer.model_fields
    assert "answer_status" in qa.Answer.model_fields


def test_the_cap_is_a_setting_with_a_default_of_30_seconds():
    from filingsage.config import Settings

    assert Settings(_env_file=None, llm_timeout_seconds=7).llm_timeout_seconds == 7
    assert Settings(_env_file=None).llm_timeout_seconds == 30.0


def test_both_sdks_are_given_the_same_time_limit(monkeypatch):
    monkeypatch.setattr(qa, "_llm_timeout", lambda: 12.0)
    seen: dict = {}

    class FakeGroq:
        def __init__(self, **kwargs):
            seen["groq"] = kwargs
            reply = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="x"))])
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **k: reply))

    class FakeGemini:
        def __init__(self, **kwargs):
            def generate_content(**k):
                seen["gemini"] = k["config"].http_options.timeout
                return SimpleNamespace(text="x")

            self.models = SimpleNamespace(generate_content=generate_content)

    monkeypatch.setitem(sys.modules, "groq", SimpleNamespace(Groq=FakeGroq))
    monkeypatch.setattr("google.genai.Client", FakeGemini)

    qa._call_groq("p")
    qa._call_gemini("p")

    assert seen["groq"]["timeout"] == 12.0
    assert seen["gemini"] == 12_000  # the Gemini SDK counts in milliseconds
