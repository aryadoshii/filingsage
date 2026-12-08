"""Write down what retrieval returns for six fixed questions, for before/after
comparisons while there is no eval set (roadmap L12).

    docker compose exec -T worker python - --out /app/data/spot.md \\
        < scripts/spot_check_retrieval.py

Mirrors /qa's retrieval path: scope to the company the question names, hybrid
search, cross-encoder rerank — then records the top 5 passages. No LLM call,
no scores: just the raw passages, so a change to parsing or chunking can be
read side by side. The date-restriction used for "latest" questions is not
applied here, and none of these questions asks for recent results, so the
comparison isolates what changed in the indexed text.

Each passage also lists any page furniture found anywhere in its full text
(not only the 200 characters shown), by two fixed patterns.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from filingsage.db.models import Company
from filingsage.db.session import session_scope
from filingsage.gold.rerank import rerank
from filingsage.gold.retrieval import search
from filingsage.gold.scope import detect_ticker

QUESTIONS = [
    "What are Apple's main competitive risks?",
    "How does Apple describe its reliance on outsourcing partners for manufacturing?",
    "Are there any ongoing legal proceedings at JPMorgan?",
    "What does JPMorgan say about credit risk in its loan portfolio?",
    "How did Tesla describe demand for its vehicles?",
    "Which companies describe risks from regulation of artificial intelligence?",
]
TOP = 5
SHOWN_CHARS = 200
FURNITURE = [
    re.compile(r"\|\s*(?:Q[1-4]\s+)?\d{4}\s+Form\s+10-[KQ]\s*\|\s*\d*"),
    re.compile(r"Table of Contents", re.IGNORECASE),
]


def _furniture(text: str) -> list[str]:
    return sorted({" ".join(m.group().split()) for p in FURNITURE for m in p.finditer(text)})


def report() -> str:
    with session_scope() as session:
        companies = [(t, n) for t, n in session.execute(select(Company.ticker, Company.name))]
    out = [f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC. Top {TOP} passages after rerank."]
    for number, question in enumerate(QUESTIONS, start=1):
        ticker = detect_ticker(question, companies)
        passages = rerank(question, search(question, ticker=ticker), top_k=TOP)
        out.append(f"\n#### {number}. {question}\n\nSearched: {ticker or 'all companies'}\n")
        for rank, p in enumerate(passages, start=1):
            snippet = " ".join(p.text.split())[:SHOWN_CHARS]
            found = _furniture(p.text)
            out.append(
                f"{rank}. **{p.ticker} {p.form_type}** filed {p.filed_at}, `{p.section}`"
                f" ({p.accession_number})\n\n   > {snippet}\n\n"
                f"   Page furniture in this passage: {', '.join(f'`{f}`' for f in found) or 'none'}\n"
            )
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Record retrieval results for fixed questions.")
    parser.add_argument("--out", default="-", help="markdown file to write ('-' = stdout)")
    args = parser.parse_args(argv)
    text = report()
    if args.out == "-":
        sys.stdout.write(text)
    else:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text)
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
