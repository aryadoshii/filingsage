"""Measure five "latest quarter revenue" questions: where the passages holding
the revenue figure rank, and what /qa answers.

    docker compose exec -T api python - < scripts/measure_latest_quarter.py
    docker compose exec -T api python - --asks 0 < scripts/measure_latest_quarter.py

Runs inside the api container (it needs the index and the models). Ranks follow
/qa's own path: scope to the company the question names, search the recent
window first, then rerank every candidate. "Holds the figure" means the
passage's text contains that quarter's revenue as written below — a fixed,
checkable test, not a relevance judgement. No score is tuned here.

An answer that is the canned "not enough information" text, although search
found candidates, means no language model replied (rate limit, outage). That is
counted as "no model reply", never as the filings lacking the answer. Which
provider replied is only visible in the API's log.

The expected figures are the quarter of each company's newest earnings release
when this was written (December 2026), checked against XBRL where a 10-Q for
that quarter had been filed. NVIDIA's release was ahead of its 10-Q. Update
them after new results.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime

from sqlalchemy import select

from filingsage.db.models import Company
from filingsage.db.session import session_scope
from filingsage.gold.qa import _INSUFFICIENT_EVIDENCE_MESSAGE, LLM_CONTEXT_TOP_N
from filingsage.gold.recency import recent_since
from filingsage.gold.rerank import rerank
from filingsage.gold.retrieval import search
from filingsage.gold.scope import detect_ticker

# (question, revenue of the latest reported quarter, pattern for it in a passage)
QUESTIONS = [
    ("How did Tesla's revenue change in its latest quarter?",
     "$28,046M", r"28,046|\$\s?28\.0\s?(?:billion|B\b)"),
    ("How did Google's revenue change in its latest quarter?",
     "$127,577M", r"127,577|\$\s?127\.6\s?(?:billion|B\b)"),
    ("How did JPMorgan's revenue change in its latest quarter?",
     "$50,172M", r"50,172|\$\s?50\.2\s?(?:billion|B\b)"),
    ("How did NVIDIA's revenue change in its latest quarter?",
     "$115,844M", r"115,844|\$\s?115\.8\s?(?:billion|B\b)"),
    ("How did Meta's revenue change in its latest quarter?",
     "$64,601M", r"64,601|\$\s?64\.60?\s?(?:billion|B\b)"),
]
API = "http://localhost:8000"
RATE_LIMIT_WAIT_SECONDS = 61
# The fallback provider has been seen to take minutes.
ASK_TIMEOUT_SECONDS = 400


def _get(url: str, body: dict | None = None) -> object:
    request = urllib.request.Request(
        url, data=None if body is None else json.dumps(body).encode(),
        headers={"content-type": "application/json"},
    )
    for _ in range(3):
        try:
            with urllib.request.urlopen(request, timeout=ASK_TIMEOUT_SECONDS) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
            time.sleep(RATE_LIMIT_WAIT_SECONDS)
    raise RuntimeError(f"still rate limited: {url}")


def ranks(question: str, pattern: str, companies: list[tuple[str, str]]) -> list[str]:
    ticker = detect_ticker(question, companies)
    since = recent_since(question)
    fused = search(question, ticker=ticker, since=since)
    reranked = rerank(question, fused, top_k=len(fused))
    after = {r.chunk_id: i for i, r in enumerate(reranked, start=1)}
    figure = re.compile(pattern)
    out = [f"Searched {ticker} since {since}: {len(fused)} candidates; "
           f"the model sees the top {LLM_CONTEXT_TOP_N} after rerank.", ""]
    holding = [(i, r) for i, r in enumerate(fused, start=1) if figure.search(r.text)]
    if not holding:
        out.append("**No candidate holds the figure.**")
    else:
        out += ["| Passage holding the figure | Fused rank | Rerank rank | Model sees it |",
                "|---|---|---|---|"]
        out += [f"| {r.form_type} {r.filed_at} `{r.section}` (chunk {r.chunk_id}) | {i} "
                f"| {after[r.chunk_id]} | {'yes' if after[r.chunk_id] <= LLM_CONTEXT_TOP_N else 'no'} |"
                for i, r in holding]
    out += ["", f"Top {LLM_CONTEXT_TOP_N} after rerank: " + "; ".join(
        f"{r.form_type} {r.filed_at} `{r.section}`" for r in reranked[:LLM_CONTEXT_TOP_N])]
    return out


def ask(question: str) -> tuple[str, str, str]:
    """(verdict, answer text, cited sources)."""
    try:
        answer = _get(f"{API}/qa", {"question": question})
    except (TimeoutError, urllib.error.URLError) as exc:
        return "no model reply", f"request failed: {exc}", ""
    if answer["answer"] == _INSUFFICIENT_EVIDENCE_MESSAGE:
        return "no model reply", answer["answer"], ""
    ids = sorted({cid for claim in answer["claims"] for cid in claim["chunk_ids"]})
    if not ids:
        return "insufficient", answer["answer"], ""
    cited = _get(f"{API}/citations?ids={','.join(map(str, ids))}")
    sources = sorted({f"{c['form_type']} {c['filed_at']} `{c['section']}`" for c in cited})
    verdict = "partial" if answer["insufficient_evidence"] else "answered"
    return verdict, answer["answer"], "; ".join(sources)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Measure the latest-quarter revenue questions.")
    parser.add_argument("--asks", type=int, default=3, help="times to ask each question (0 = ranks only)")
    parser.add_argument("--only", help="only questions containing this word, e.g. Meta")
    args = parser.parse_args(argv)
    with session_scope() as session:
        companies = [(t, n) for t, n in session.execute(select(Company.ticker, Company.name))]

    print(f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC.")
    for question, label, pattern in QUESTIONS:
        if args.only and args.only.lower() not in question.lower():
            continue
        print(f"\n#### {question}\n\nRevenue to find: {label}.")
        print("\n".join(ranks(question, pattern, companies)), flush=True)
        runs = [ask(question) for _ in range(args.asks)]
        if not runs:
            continue
        figure = re.compile(pattern)
        verdicts = [v for v, _, _ in runs]
        print(f"\nAsked {len(runs)} times: answered {verdicts.count('answered')}, "
              f"partial {verdicts.count('partial')}, insufficient {verdicts.count('insufficient')}, "
              f"no model reply {verdicts.count('no model reply')}; "
              f"states {label} in {sum(bool(figure.search(a)) for _, a, _ in runs)}.")
        for number, (verdict, answer, sources) in enumerate(runs, start=1):
            print(f"\n{number}. *{verdict}*: {' '.join(answer.split())}")
            if sources:
                print(f"   Cited: {sources}")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
