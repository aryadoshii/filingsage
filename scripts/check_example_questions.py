"""Ask every example question the dashboard shows and say which get answered.

    python scripts/check_example_questions.py            (stack running)
    python scripts/check_example_questions.py --repeat 3

Goes through the running API's POST /qa, so it uses the real index and a real
language model. That is why it isn't a CI test: it needs the stack and a
provider key, and the model's answers vary — use --repeat before trusting a
result either way. Exits 1 if any question was ever not answered.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ui"))

from filingsage_ui.examples import ASK_EXAMPLES, COMPANY_EXAMPLE  # noqa: E402


def questions(company_ticker: str) -> list[tuple[str, str | None]]:
    """(question, ticker to scope it to) for everything the dashboard shows."""
    return [*((q, None) for q in ASK_EXAMPLES), (COMPANY_EXAMPLE, company_ticker)]


# What /qa says when retrieval found nothing OR no language model replied
# (rate limit, outage). Search always finds candidates for these questions, so
# here it means no reply — not that the filings lack the answer. A test keeps
# this equal to gold/qa.py's text.
NO_ANSWER_TEXT = "I don't have enough information in the filings I've indexed to answer this."


def verdict(answer: dict) -> str:
    if not answer["claims"]:
        return "no model reply" if answer["answer"] == NO_ANSWER_TEXT else "insufficient"
    return "partial" if answer["insufficient_evidence"] else "answered"


RATE_LIMIT_WAIT_SECONDS = 61  # the API allows a fixed number of questions per minute


def ask(
    api: str, question: str, ticker: str | None, *, sleep: Callable[[float], None] = time.sleep
) -> dict:
    body = {"question": question} | ({"ticker": ticker} if ticker else {})
    request = urllib.request.Request(
        f"{api}/qa", data=json.dumps(body).encode(),
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code != 429:
            raise
        print(f"rate limited, waiting {RATE_LIMIT_WAIT_SECONDS}s…", file=sys.stderr)
        sleep(RATE_LIMIT_WAIT_SECONDS)
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.load(response)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--ticker", default="AAPL", help="company for the company-page example")
    parser.add_argument("--repeat", type=int, default=1, help="ask each question this many times")
    args = parser.parse_args(argv)

    all_answered = True
    for question, ticker in questions(args.ticker):
        verdicts = []
        for _ in range(args.repeat):
            try:
                verdicts.append(verdict(ask(args.api, question, ticker)))
            except urllib.error.HTTPError as exc:
                verdicts.append(f"HTTP {exc.code}")
            except OSError as exc:
                raise SystemExit(f"can't reach {args.api}: {exc}. Is the stack up?") from None
        all_answered &= all(v == "answered" for v in verdicts)
        scope = f" [{ticker}]" if ticker else ""
        print(f"{', '.join(verdicts):<30} {question}{scope}")
    return 0 if all_answered else 1


if __name__ == "__main__":
    raise SystemExit(main())
