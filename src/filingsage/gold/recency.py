"""Does a question ask for the latest results? Then search recent filings first.

"How did Tesla describe demand in its latest quarter?" searched every filing
equally, so a passage from two years ago could outrank this quarter's. When
a question asks for the latest/most recent/this or last quarter and carries
no date filter of its own, retrieval looks at filings from the last
RECENT_DAYS days first, and only widens if that finds nothing (spec §6's
retrieval-expansion retry, applied narrowly).

Simple string matching, same reasoning as gold/scope.py: instant, free,
predictable, testable. It stays off when the wording points elsewhere:
* a year is named ("latest 2024 results") — the asker chose the period;
* the annual report is asked for ("latest 10-K"), or the form filter is
  10-K: the latest 10-K is often older than the window, and restricting
  would quietly answer from 10-Qs and 8-Ks instead.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

RECENT_DAYS = 180

_ASKS_FOR_RECENT = re.compile(
    r"\b(?:latest|most recent|newest"
    r"|(?:this|last|current|past|recent) quarter"
    r"|recent (?:results|earnings|filings?|quarters)"
    r"|recently (?:reported|filed|announced))\b",
    re.IGNORECASE,
)
_NAMES_A_PERIOD = re.compile(r"\b(?:19|20)\d\d\b")
_ASKS_FOR_ANNUAL = re.compile(r"\b(?:10-?k|annual)\b", re.IGNORECASE)


def asks_for_recent(question: str) -> bool:
    if not _ASKS_FOR_RECENT.search(question):
        return False
    return not (_NAMES_A_PERIOD.search(question) or _ASKS_FOR_ANNUAL.search(question))


def recent_since(
    question: str, *, form_type: str | None = None, today: date | None = None
) -> date | None:
    """The date to restrict a first search to, or None to search everything."""
    if form_type == "10-K" or not asks_for_recent(question):
        return None
    return (today or date.today()) - timedelta(days=RECENT_DAYS)
