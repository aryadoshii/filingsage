"""Remove page furniture from a filing's text lines before sectioning.

A filing is a paginated document: every page repeats a running footer or
header, a page number and often a "Table of Contents" link. Linearised to
text, those land in the middle of sentences, then in chunks, embeddings and
cited excerpts ("...intellectual property. Apple Inc. | 2025 Form 10-K | 2
The Company's ability..."). Pure function: lines in, lines out, plus a count
of what was removed.

The rule is "when unsure, keep it". Filing text linearises one table cell per
line, so most short repeated lines are real content ("Total", "(in
millions)", column dates) and most lone numbers are table values. Each kind
of furniture therefore has to match a specific shape, not just repeat:

* **footers** — "<name> | 2025 Form 10-K | 7" or "<name>/2025 Form 10-K",
  seen MIN_REPEATS+ times (ignoring the page number).
* **toc_links** — a line that is exactly "Table of Contents", including the
  two-line forms "Table of / Contents" and "Table / of Contents".
* **running_headers** — repeated MIN_REPEATS+ times AND one of: the company's
  name next to a Table of Contents link; "Notes to ... Financial Statements"
  or "(Continued)"; a bare "PART II / Item 8" pair. The first occurrence is
  always kept, so a title or section marker never disappears entirely.
* **page_numbers** — "Page 2", "- 2 -", "F-12" on their own, but not when the
  surrounding lines show it's a cross-reference split out of a sentence
  ("...Management on / page 150 / for further information"; lowercase "page
  150" is always kept). Or a bare number directly next to furniture above
  that also fits the page sequence of its neighbours; a dotted one ("39.")
  only BEFORE the furniture, because after a header it's a note number.
* **inline_fragments** — "<Company> | <Year> Form 10-K | <n>" inside a longer
  line, anchored on the filing company's own name so no other words go.

Lines longer than MAX_FURNITURE_CHARS are never removed whole.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

MIN_REPEATS = 3
MAX_FURNITURE_CHARS = 120
PAGE_STEP = 5  # consecutive page-number candidates differ by at most this

KINDS = ("footers", "toc_links", "running_headers", "page_numbers", "inline_fragments")

_PERIOD_FORM = r"(?:Q[1-4]\s+)?(?:19|20)\d\d\s+Form\s+10-[KQ](?:/A)?"
_FOOTER_RE = re.compile(
    rf"^.{{0,60}}?\s*[|/]\s*{_PERIOD_FORM}(?:\s*[|/]\s*\d{{1,3}})?$", re.IGNORECASE
)
_TOC_RE = re.compile(r"^table\s+of\s+contents$", re.IGNORECASE)
_NOTES_HEADER_RE = re.compile(
    r"^(?:\(continued\)|notes to (?:the )?(?:condensed )?consolidated financial statements"
    r"(?:\s*\((?:continued|unaudited)\))?)$",
    re.IGNORECASE,
)
_PART_ONLY_RE = re.compile(r"^part\s+(?:i{1,3}|iv)$", re.IGNORECASE)
# No period and no title: "Item 8". A real heading reads "Item 8." or "ITEM 8. FINANCIAL ..."
_BARE_ITEM_RE = re.compile(r"^item\s+\d{1,2}[a-z]?$", re.IGNORECASE)
# Case-sensitive on purpose: running footers say "Page 2", while "page 150"
# on its own line is a hyperlinked cross-reference in the middle of a sentence.
_EXPLICIT_PAGE_RE = re.compile(r"^(?:(?:Page|PAGE)\s+\d{1,3}|[-–—]\s*\d{1,3}\s*[-–—]|F-\d{1,3})$")
_BARE_NUMBER_RE = re.compile(r"^(\d{1,3})(\.?)$")
_LEADS_INTO_REFERENCE_RE = re.compile(r"\b(?:page|pages|on|see|at|to|in|and)$", re.IGNORECASE)


@dataclass
class StripResult:
    lines: list[str]
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def _company_key(name: str) -> str:
    return " ".join(name.lower().replace(",", "").split()).rstrip(".")


def _inline_pattern(company: str) -> re.Pattern | None:
    words = [re.escape(w) for w in _company_key(company).split()]
    if not words:
        return None
    name = r",?\s+".join(words)
    return re.compile(
        rf"\s*(?<![\w-]){name}\.?\s*[|/]\s*{_PERIOD_FORM}\s*[|/]\s*\d{{1,3}}(?![\w.,])\s*",
        re.IGNORECASE,
    )


def _footer_lines(lines: list[str]) -> set[int]:
    shapes: dict[str, list[int]] = {}
    for i, line in enumerate(lines):
        if len(line) <= MAX_FURNITURE_CHARS and _FOOTER_RE.match(line):
            shapes.setdefault(re.sub(r"\d+", "#", line.lower()), []).append(i)
    return {i for found in shapes.values() if len(found) >= MIN_REPEATS for i in found}


def _toc_lines(lines: list[str]) -> set[int]:
    out: set[int] = set()
    for i, line in enumerate(lines):
        if _TOC_RE.match(line):
            out.add(i)
        elif i + 1 < len(lines) and line.lower() in ("table", "table of") \
                and _TOC_RE.match(f"{line} {lines[i + 1]}"):
            out.update((i, i + 1))
    return out


def _running_headers(lines: list[str], company: str, toc: set[int]) -> tuple[set[int], set[int]]:
    """(every line that is part of a running header, the subset to remove) —
    the difference is each header's first occurrence, which is kept."""
    occurrences: dict[tuple, list[tuple[int, ...]]] = {}
    key_of_company = _company_key(company)
    company_forms = {key_of_company, f"{key_of_company} and subsidiaries"} - {""}
    for i, line in enumerate(lines):
        if len(line) > MAX_FURNITURE_CHARS:
            continue
        lowered = _company_key(line)
        next_to_toc = any(j in toc for j in (i - 1, i + 1))
        if (lowered in company_forms and next_to_toc) or _NOTES_HEADER_RE.match(line):
            occurrences.setdefault(("line", lowered), []).append((i,))
        elif _BARE_ITEM_RE.match(line) and i > 0 and _PART_ONLY_RE.match(lines[i - 1]):
            pair = ("pair", lines[i - 1].lower(), line.lower())
            occurrences.setdefault(pair, []).append((i - 1, i))
    members: set[int] = set()
    remove: set[int] = set()
    for found in occurrences.values():
        if len(found) >= MIN_REPEATS:
            members.update(i for group in found for i in group)
            remove.update(i for group in found[1:] for i in group)
    return members, remove


def _is_cross_reference(lines: list[str], i: int) -> bool:
    """Does the line sit inside a sentence — the one before leads into it, or
    the one after carries on in lowercase or with punctuation?"""
    before = lines[i - 1] if i else ""
    after = lines[i + 1] if i + 1 < len(lines) else ""
    return bool(_LEADS_INTO_REFERENCE_RE.search(before)) or after[:1].islower() \
        or after[:1] in (",", ";", ".", ")")


def _page_numbers(lines: list[str], anchors: set[int]) -> set[int]:
    explicit = {
        i for i, line in enumerate(lines)
        if _EXPLICIT_PAGE_RE.match(line) and not _is_cross_reference(lines, i)
    }
    candidates = [
        (i, int(m.group(1)))
        for i, line in enumerate(lines)
        if i not in anchors and (m := _BARE_NUMBER_RE.match(line))
        and (i + 1 in anchors or (i - 1 in anchors and not m.group(2)))
    ]
    sequential: set[int] = set()
    for k, (i, number) in enumerate(candidates):
        before = candidates[k - 1][1] if k else None
        after = candidates[k + 1][1] if k + 1 < len(candidates) else None
        if (before is not None and 0 < number - before <= PAGE_STEP) or (
            after is not None and 0 < after - number <= PAGE_STEP
        ):
            sequential.add(i)
    return explicit | sequential


def strip_boilerplate(lines: list[str], *, company: str = "") -> StripResult:
    footers = _footer_lines(lines)
    toc = _toc_lines(lines)
    header_members, headers = _running_headers(lines, company, toc)
    pages = _page_numbers(lines, footers | toc | header_members)

    removed = {"footers": footers, "toc_links": toc - footers, "running_headers": headers - toc,
               "page_numbers": pages - footers - toc - headers}
    counts = Counter({kind: len(found) for kind, found in removed.items()})
    drop = set().union(*removed.values())

    inline = _inline_pattern(company)
    kept: list[str] = []
    for i, line in enumerate(lines):
        if i in drop:
            continue
        if inline is not None:
            line, n = inline.subn(" ", line)
            if n:
                counts["inline_fragments"] += n
                line = line.strip()
                if not line:
                    continue
        kept.append(line)
    return StripResult(kept, {kind: counts[kind] for kind in KINDS})
