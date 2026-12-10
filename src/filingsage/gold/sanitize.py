"""Keep chunk ids out of the prose of an answer.

The model is told to put chunk ids only in each claim's `chunk_ids` list, but
sometimes writes "(chunk_id 15697, 15423)" or "[chunk 15697]" into the answer
or a claim as well. Those numbers mean nothing to a reader, so `strip_chunk_refs`
removes them from text before it leaves /qa. It touches nothing else, and never
the `chunk_ids` lists themselves, which is where citations live.

Deliberately narrow, so ordinary prose survives: a reference is only removed
when it is a "chunk" word *followed by a number*, and either wrapped in
brackets or written as `chunk_id`/`chunk id`. "A chunk of cash flow", "chunk 3
of the" (unbracketed, no "id") and bare numbers are left alone.
"""

from __future__ import annotations

import re

# chunk, chunks, chunk_id, chunk id, chunk_ids ...
_KEY = r"chunk(?:[_ ]?ids?|s)?"
_SEP = r"\s*(?:,|;|&|and)\s*"
_NUMS = rf"\d+(?:{_SEP}\d+)*"
# "chunk_id 15697", "chunk_id: 1, 2", "chunk=[1, 2]", "chunk #7"
_ITEM = rf"{_KEY}\s*[:=#]?\s*\[?\s*{_NUMS}\s*\]?"
_ITEMS = rf"{_ITEM}(?:{_SEP}{_ITEM})*"
_LEAD = r"(?:(?:see|from|per|sources?|cited in|citing)\s*:?\s+)?"

# "(chunk_id 123, 456)", "[chunk 123]", "(see chunk_id 1; chunk_id 2)": the
# whitespace before it goes too, so "risks (chunk 1)." reads "risks."
_BRACKETED = re.compile(rf"[ \t]*[(\[]\s*{_LEAD}{_ITEMS}\s*[)\]]", re.IGNORECASE)
# "chunk_id: 123" / "chunk id 123" with no brackets. Needs "id": an unbracketed
# "chunk 3" could be ordinary prose.
_BARE = re.compile(rf"[ \t]*\bchunk[_ ]?ids?\s*[:=#]?\s*\[?\s*{_NUMS}\s*\]?", re.IGNORECASE)
# What removal can leave behind: an empty pair, a doubled comma.
_EMPTY_PAIR = re.compile(r"[ \t]*(?:\(\s*\)|\[\s*\])")
_DOUBLE_COMMA = re.compile(r",(\s*),")


def strip_chunk_refs(text: str) -> str:
    """`text` without chunk-id references; unchanged, character for character,
    if it had none."""
    cleaned = _BARE.sub("", _BRACKETED.sub("", text))
    if cleaned == text:
        return text
    # Removing a reference inside another pair ("((chunk 1))") can leave "()".
    previous = None
    while previous != cleaned:
        previous = cleaned
        cleaned = _EMPTY_PAIR.sub("", cleaned)
    cleaned = _DOUBLE_COMMA.sub(",", cleaned)
    return cleaned.strip()
