"""Example questions live in ui/filingsage_ui/examples.py and nowhere else, so
scripts/check_example_questions.py asks everything a visitor can see."""

import ast
import importlib.util
import io
import urllib.error
from pathlib import Path

from filingsage_ui import examples

ROOT = Path(__file__).parent.parent
UI = ROOT / "ui"
EXAMPLES_MODULE = UI / "filingsage_ui" / "examples.py"


def _strings(path: Path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


def test_no_example_question_is_written_anywhere_else_in_the_ui():
    stray = {
        f"{path.relative_to(ROOT)}: {text!r}"
        for path in UI.rglob("*.py")
        if path != EXAMPLES_MODULE
        for text in _strings(path)
        if text.rstrip().endswith("?") and len(text.split()) >= 4
    }

    assert not stray, "move these into ui/filingsage_ui/examples.py"


def test_the_views_show_the_listed_examples():
    ask = (UI / "views" / "ask.py").read_text()
    company = (UI / "views" / "company.py").read_text()

    assert "ASK_EXAMPLES" in ask and "COMPANY_EXAMPLE" in company


def _checker():
    path = ROOT / "scripts" / "check_example_questions.py"
    spec = importlib.util.spec_from_file_location("check_example_questions", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_checker_asks_every_example_and_the_company_one_is_scoped():
    asked = _checker().questions("MSFT")

    assert [q for q, _ in asked] == [*examples.ASK_EXAMPLES, examples.COMPANY_EXAMPLE]
    assert [t for _, t in asked] == [None] * len(examples.ASK_EXAMPLES) + ["MSFT"]


def test_checker_tells_answered_partial_and_insufficient_apart():
    verdict = _checker().verdict
    claim = {"text": "x", "chunk_ids": [1]}

    assert verdict({"claims": [claim], "insufficient_evidence": False}) == "answered"
    assert verdict({"claims": [claim], "insufficient_evidence": True}) == "partial"
    assert verdict({"claims": [], "insufficient_evidence": False}) == "insufficient"
    assert verdict({"claims": [], "insufficient_evidence": True}) == "insufficient"


def test_checker_does_not_mistake_a_missing_model_reply_for_missing_evidence():
    checker = _checker()
    unavailable = {"claims": [], "insufficient_evidence": False, "answer_status": "model_unavailable"}
    no_evidence = {"claims": [], "insufficient_evidence": True, "answer_status": "insufficient_evidence"}

    assert checker.verdict(unavailable) == "no model reply"
    assert checker.verdict(no_evidence) == "insufficient"


def test_checker_waits_out_the_rate_limit_instead_of_reporting_a_failure(monkeypatch):
    checker = _checker()
    replies = [urllib.error.HTTPError("u", 429, "slow down", {}, None), io.BytesIO(b'{"a": 1}')]

    def urlopen(request, timeout):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(checker.urllib.request, "urlopen", urlopen)
    waits: list[float] = []

    assert checker.ask("http://api", "Q?", None, sleep=waits.append) == {"a": 1}
    assert waits == [checker.RATE_LIMIT_WAIT_SECONDS]


def test_checker_generates_follow_ups_with_the_dashboards_own_template_code():
    checker = _checker()
    citation = {
        "chunk_id": 1, "ticker": "AAPL", "company": "Apple Inc.", "form_type": "10-K",
        "filed_at": "2025-10-31", "section": "risk_factors", "accession_no": "a",
        "edgar_url": "u", "text": "t",
    }
    answer = {"answer": "x", "answer_status": "answered", "claims": [{"text": "c", "chunk_ids": [1]}]}

    asked = checker.follow_ups_for("What are the risks?", answer, [citation])

    assert len(asked) == 3
    assert all("Apple Inc." in q for q in asked)
    # nothing is offered after an answer that wasn't a full one, so nothing is checked
    partial = {**answer, "answer_status": "insufficient_evidence"}
    assert checker.follow_ups_for("q", partial, [citation]) == []


def test_checker_main_asks_each_follow_up_and_reports_it(monkeypatch, capsys):
    checker = _checker()
    asked: list[tuple[str, str | None]] = []
    answered = {"answer_status": "answered", "insufficient_evidence": False,
                "claims": [{"text": "c", "chunk_ids": [1]}]}
    monkeypatch.setattr(checker, "ask", lambda api, q, t, **k: asked.append((q, t)) or answered)
    monkeypatch.setattr(checker, "fetch_citations", lambda api, a: [])
    monkeypatch.setattr(checker, "follow_ups_for", lambda q, a, c: ["Follow one?", "Follow two?"])

    code = checker.main(["--ticker", "MSFT"])

    out = capsys.readouterr().out
    assert code == 0
    assert out.count("follow-up: Follow one?") == len(examples.ASK_EXAMPLES) + 1
    assert ("Follow two?", "MSFT") in asked  # a follow-up keeps the scope of its question
    assert checker.main(["--no-follow-ups"]) == 0
    assert out.count("follow-up:") == 2 * (len(examples.ASK_EXAMPLES) + 1)
