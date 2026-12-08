"""Bronze -> silver: parse, section, quality-check, write typed Parquet.

Spec §5: "Data-quality checks here (non-empty sections, encoding, dedupe by
text hash) — failures quarantine the filing and emit filing.parse_failed."
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from filingsage.connectors.models import FilingRef
from filingsage.parsing.boilerplate import StripResult, strip_boilerplate
from filingsage.parsing.html import html_to_lines
from filingsage.parsing.sections import (
    PRESS_RELEASE_HEADING,
    PRESS_RELEASE_SECTION,
    Section,
    split_sections,
)

MIN_SECTION_CHARS = 50  # below this, a "section" is a stray heading, not content

# The submission wrapper EDGAR leaves at the top of an exhibit file (type,
# sequence, file name), which a parser would read as the document's first lines.
_SGML_WRAPPER_RE = re.compile(r"\A\s*<DOCUMENT>.*?<TEXT>", re.IGNORECASE | re.DOTALL)

_SCHEMA = pa.schema(
    [
        pa.field("cik", pa.int64()),
        pa.field("ticker", pa.string()),
        pa.field("accession_number", pa.string()),
        pa.field("form_type", pa.string()),
        pa.field("filed_at", pa.date32()),
        pa.field("section", pa.string()),
        pa.field("item_no", pa.string()),
        pa.field("heading", pa.string()),
        pa.field("seq", pa.int32()),
        pa.field("text", pa.string()),
        pa.field("text_hash", pa.string()),
        pa.field("char_count", pa.int32()),
    ]
)


class ParseQuarantineError(Exception):
    """Raised when a filing fails data-quality checks (spec §5).

    Caller (Celery task, later increment) catches this, marks the filing
    QUARANTINED, and emits filing.parse_failed with the reason.
    """


@dataclass(frozen=True, slots=True)
class ParseResult:
    silver_path: Path
    section_count: int
    duplicate_count: int  # sections dropped as exact duplicates of an earlier one
    stripped: dict[str, int]  # page-furniture lines/fragments removed, by kind
    press_release_chars: int = 0  # 0 = no exhibit, or one with no text in it


def _dedupe(sections: list[Section]) -> tuple[list[Section], int]:
    """Drop exact-duplicate sections by content hash (spec: "dedupe by text hash").

    Boilerplate legal sections are sometimes repeated verbatim within a
    filing (e.g. quoted in both a summary and a full section); keeping only
    the first occurrence avoids double-counting in retrieval later.
    """
    seen: set[str] = set()
    kept: list[Section] = []
    dropped = 0
    for s in sections:
        h = hashlib.sha256(s.text.encode("utf-8")).hexdigest()
        if h in seen:
            dropped += 1
            continue
        seen.add(h)
        kept.append(s)
    return kept, dropped


def section_document(
    html: str, form_type: str, company: str = ""
) -> tuple[StripResult, list[Section]]:
    """The text half of parsing, without any I/O: HTML to cleaned lines to the
    sections that would be indexed. audit-coverage runs this same function, so
    what it measures is what the pipeline stores."""
    # Page furniture goes before sectioning: a repeated "PART II / Item 8"
    # page header would otherwise start a new section on every page.
    cleaned = strip_boilerplate(html_to_lines(html), company=company)
    sections = split_sections(cleaned.lines, form_type)
    return cleaned, [s for s in sections if len(s.text) >= MIN_SECTION_CHARS]


def press_release_section(html: str, company: str = "") -> tuple[StripResult, Section | None]:
    """An Exhibit 99.1 as one section: the same line extraction and boilerplate
    stripping as a filing, with table rows kept on one line. None if there is
    no real text (an exhibit made only of images)."""
    lines = html_to_lines(_SGML_WRAPPER_RE.sub("", html), join_table_rows=True)
    cleaned = strip_boilerplate(lines, company=company)
    text = "\n".join(cleaned.lines)
    if len(text) < MIN_SECTION_CHARS:
        return cleaned, None
    return cleaned, Section(
        key=PRESS_RELEASE_SECTION, item_no="99.1", heading=PRESS_RELEASE_HEADING, text=text
    )


def _read_bronze(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ParseQuarantineError(f"encoding error reading {path.name}: {exc}") from exc


def parse_to_silver(
    bronze_path: Path, ref: FilingRef, silver_dir: Path, *, exhibit_path: Path | None = None
) -> ParseResult:
    """Parse one bronze document, and its press release if it has one, into a
    silver Parquet file.

    Raises ParseQuarantineError (never writes partial output) if:
      - the document can't be decoded as text at all
      - zero recognized sections are found
      - every found section is empty/near-empty after whitespace stripping
    """
    cleaned, sections = section_document(_read_bronze(bronze_path), ref.form_type, ref.company)
    stripped = dict(cleaned.counts)
    press_release_chars = 0
    if exhibit_path is not None:
        exhibit_cleaned, release = press_release_section(_read_bronze(exhibit_path), ref.company)
        for kind, count in exhibit_cleaned.counts.items():
            stripped[kind] = stripped.get(kind, 0) + count
        if release is not None:
            sections = [*sections, release]
            press_release_chars = len(release.text)

    if not sections:
        raise ParseQuarantineError(
            f"no sections >= {MIN_SECTION_CHARS} chars found for "
            f"{ref.form_type} {ref.accession_number} (bronze may be malformed, "
            f"or this filer's markup doesn't match our Item-heading pattern)"
        )

    sections, duplicate_count = _dedupe(sections)

    rows = {
        "cik": [], "ticker": [], "accession_number": [], "form_type": [], "filed_at": [],
        "section": [], "item_no": [], "heading": [], "seq": [], "text": [],
        "text_hash": [], "char_count": [],
    }
    for seq, s in enumerate(sections):
        rows["cik"].append(ref.cik)
        rows["ticker"].append(ref.ticker)
        rows["accession_number"].append(ref.accession_number)
        rows["form_type"].append(ref.form_type)
        rows["filed_at"].append(ref.filed_at)
        rows["section"].append(s.key)
        rows["item_no"].append(s.item_no)
        rows["heading"].append(s.heading)
        rows["seq"].append(seq)
        rows["text"].append(s.text)
        rows["text_hash"].append(hashlib.sha256(s.text.encode("utf-8")).hexdigest())
        rows["char_count"].append(len(s.text))

    table = pa.table(rows, schema=_SCHEMA)

    dest = silver_dir / "filings" / f"{ref.accession_number}.parquet"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".parquet.tmp")
    pq.write_table(table, tmp)
    tmp.replace(dest)  # atomic, same reasoning as bronze fetch

    return ParseResult(
        silver_path=dest, section_count=len(sections), duplicate_count=duplicate_count,
        stripped=stripped, press_release_chars=press_release_chars,
    )