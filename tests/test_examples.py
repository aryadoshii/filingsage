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
