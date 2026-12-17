#!/usr/bin/env python3
"""Turn the California Legislature's bulk archive into static JSON files for one code.

The Legislature publishes every code section in `pubinfo_<year>.zip` at
https://downloads.leginfo.legislature.ca.gov/. This script reads that archive and writes:

    <out>/<code>/<section>.json   every version of one section number
    <out>/<code>/index.json       every section number, in order
    <out>/<code>/toc.json         the table of contents with the sections under each heading
    <out>/meta.json               which archive the files came from, and counts

Cloudflare serves the output directory as static files (see cloudflare/wrangler.toml).

Two properties of the data shape everything here:

* One section number can have several rows. They are versions: one that sunsets and one that
  starts later, or versions added by different statutes. The archive marks every row active
  and never says which prevails, so every version is written with its history note.
* The archive includes text that is not in effect yet. Each version carries its effective date
  and the operative, inoperative and repeal dates its history note states, so a reader can
  tell what applies on a given day.

The build refuses to write anything it cannot stand behind. See BuildError.

Standard library only. Usage:

    python3 corpus/build.py ARCHIVE.zip OUT_DIR --code EDC [--headers FILE] [--previous-count N]
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile

# Version of the JSON layout written below. Bump when a field changes meaning.
SCHEMA_VERSION = 1

# Cloudflare Workers Static Assets, Workers Free: 20,000 files per Worker version.
# https://developers.cloudflare.com/workers/platform/limits/#static-assets (read 2026-12-17)
STATIC_FILE_LIMIT = 20_000

# Refuse to publish when the number of section numbers falls by more than this fraction
# against the previous publish. Heuristic: the Education Code gains and loses well under 1%
# of its sections in a year, so a 5% fall means a truncated or mis-parsed archive.
MAX_SECTION_DROP_FRACTION = 0.05

# Refuse to publish when the table of contents places fewer than this fraction of the
# section numbers under a heading. In the December 2026 archive it places all 11,634, so
# anything under 95% means the contents tables are cut off. Heuristic, and the same 5%
# tolerance as above.
MIN_PLACED_FRACTION = 0.95

# Fewest section numbers a code may have and still be deployed. This is the check that
# works on a first publish, when there is no previous count to compare with. The Education
# Code had 11,634 in December 2026; cloudflare/verify.sh applies the same floor to the
# live site.
MIN_SECTIONS = {"EDC": 10_000}

# Column positions, from the Legislature's loader scripts in pubinfo_load.zip
# (law_section_tbl.sql, law_toc_tbl.sql, law_toc_sections_tbl.sql, codes_tbl.sql).
SECTION_COLUMNS = 18
SEC_ID, SEC_CODE, SEC_NUM = 0, 1, 2
SEC_EFFECTIVE, SEC_HISTORY, SEC_LOB = 6, 13, 14

TOC_COLUMNS = 19
TOC_CODE, TOC_DIVISION, TOC_TITLE, TOC_PART, TOC_CHAPTER, TOC_ARTICLE, TOC_HEADING = range(7)
TOC_SEQUENCE, TOC_LEVEL, TOC_TREEPATH = 10, 11, 13

TOC_SECTION_COLUMNS = 13
TS_ID, TS_CODE, TS_TREEPATH, TS_NUM, TS_ORDER = 0, 1, 2, 3, 4

CODES_COLUMNS = 2

CAML_NS = "{http://lc.ca.gov/legalservices/schemas/caml.1#}"

OFFICIAL_SECTION_URL = (
    "https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml"
    "?lawCode={code}&sectionNum={section}."
)

MONTHS = [
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
]
_DATE = r"(" + "|".join(MONTHS) + r") (\d{1,2}), (\d{4})"
# A history note is a run of statements separated by two or more spaces, for example
#   "Amended by Stats. 2026, Ch. 619, Sec. 2.   Effective September 27, 2026.   Inoperative
#    July 1, 2027, by its own provisions.   Repealed as of January 1, 2028, ..."
# Each statement is sorted into one of three kinds:
#   * a plain date for the whole section (_PLAIN_STATEMENTS), which fills a date field;
#   * a routine line that says nothing about when the version applies (_ROUTINE);
#   * anything else, which sets read_history so the reader is sent to the note.
# The third kind is the default. A wording this file has never seen is flagged, not ignored.
#
# The optional tail of a plain date says where it comes from ("by its own provisions",
# "pursuant to Section 78084", "by Sec. 9 of Ch. 2").
_TAIL = r"(?:, (?:by|pursuant to) [^;]*)?\.?$"
_PLAIN_STATEMENTS = [
    ("operative_date",
     re.compile(r"^(?:Section |Deemed |Became )?[Oo]perative (?:on )?" + _DATE + _TAIL)),
    ("inoperative_date", re.compile(r"^(?:Section )?[Ii]noperative (?:on )?" + _DATE + _TAIL)),
    ("repeal_date", re.compile(r"^Repealed (?:as of |on )?" + _DATE + _TAIL)),
]
# "Effective November 6, 2024." alone, or closing a statement such as "Approved in
# Proposition 2 at the November 5, 2024, election. Effective November 6, 2024."
_EFFECTIVE = re.compile(r"(?:^|\. )Effective " + _DATE + r"\.?$")
# Words that make a statement about timing, or make a dated statement depend on something.
# A plain date or a routine line that also contains one of these is flagged instead.
_HEDGE = re.compile(
    r"\b(if|unless|until|only|sooner|later|before|after|contingent|condition\w*|operati\w+|"
    r"inoperative|repeal\w*|supersed\w*|suspend\w*|resum\w*|applicable|prevail\w*)\b",
    re.IGNORECASE)
# Routine lines, each written to match one whole statement. Group 1, where present, is the
# enacting verb; the words after it are checked against _HEDGE.
_ROUTINE = [
    # "Amended by Stats. 1980, Ch. 1059, Sec. 1." and its variants, including the two typos
    # in the archive ("Enacted to Stats." and "Enacted by Stats,").
    re.compile(r"^((?:Added|Amended|Enacted|Repealed and added|Repealed \(in Sec\. [\d.]+\) and "
               r"added|Added by renumbering Section [\d.]+)(?: \(as [^)]*\))?) (?:by|to) "
               r"Stats[.,] \d{4}, .*$"),
    # "Added November 8, 1988, by initiative Proposition 98, Sec. 10."
    re.compile(r"^((?:Added|Amended) " + _DATE + r"), by initiative Proposition \w+.*$"),
    # Bill number: "(AB 413)", "(SB 1 5x)".
    re.compile(r"^\([A-Z]{2,4} \d+(?: \d+x)?\)$"),
    re.compile(r"^Effective " + _DATE + r"\.?$"),
    re.compile(r"^Approved in Proposition \w+ at the " + _DATE + r", election\."
               r"(?: Effective " + _DATE + r"\.)?$"),
    # Where the text came from, or what a term in it refers to.
    re.compile(r"^(Note: This section was (?:added|amended)) .*$"),
    re.compile(r"^(Note: Prop\. \w+ is titled) .*$"),
    re.compile(r"^(Note: In the text,) .*$"),
    # A pointer to the version that follows this one. Both versions are in the same file,
    # and the later one carries the operative date.
    re.compile(r"^(See later operative version)\b.*$"),
]
# A section's own text speaking about when it, or the article, chapter or part that holds
# it, starts, stops or is repealed, or what its operation depends on:
#   "This section shall remain in effect only until January 1, 2016, and as of that date is
#    repealed"; "This section shall become effective only when ..."; "The operation of this
#    section is subject to an appropriation ...".
# The history note does not always repeat this. The match is a nearness test, not a reading
# of the sentence, so it both over-marks (24415.5, where "repealed" refers to regulations)
# and under-marks. It is a prompt to read the text, nothing more.
_SELF = r"(?:section|article|chapter|part|division|title|act|initiative|statute)"
_TEXT_TIMING = re.compile(
    r"\b[Tt]his " + _SELF + r"\b[^.;]{0,160}?\b(?:operative|inoperative|repealed|"
    r"remains? in effect|ceases? to be|effective only|not be implemented|implemented only|"
    r"contingent (?:up)?on)\b"
    r"|\b(?:operation|implementation) of this " + _SELF + r"\b[^.;]{0,160}?"
    r"\b(?:contingent|subject to|only|unless)\b"
    r"|\b(?:implement|carry out) this " + _SELF + r"\s+only\b")


class BuildError(Exception):
    """The archive holds something this build does not understand, so nothing is published."""


# --------------------------------------------------------------------------------------
# Table files
# --------------------------------------------------------------------------------------

def _unescape(field: str) -> str:
    """Undo the loader's backslash escapes. Only the ones seen in the data are accepted."""
    if "\\" not in field:
        return field
    out = field.replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\x00")
    if "\\" in out:
        raise BuildError(f"unknown backslash escape in field: {field[:80]!r}")
    return out.replace("\x00", "\\")


def parse_table(data: bytes, columns: int, name: str, code_column: int, code: str | None):
    """Parse a tab-separated table file. Bare NULL becomes None, backtick quotes are removed.

    Only rows for `code` are returned and checked (None returns every row).
    """
    rows = []
    wanted = None if code is None else f"`{code}`"
    for number, line in enumerate(data.decode("utf-8").split("\n"), start=1):
        if not line:
            continue
        raw = line.split("\t")
        if wanted is not None and (len(raw) <= code_column or raw[code_column] != wanted):
            continue
        if len(raw) != columns:
            raise BuildError(f"{name} line {number}: expected {columns} columns, found {len(raw)}")
        row = []
        for field in raw:
            if field == "NULL":
                row.append(None)
            elif len(field) >= 2 and field[0] == "`" and field[-1] == "`":
                row.append(_unescape(field[1:-1]))
            else:
                row.append(_unescape(field))
        rows.append(row)
    return rows


# --------------------------------------------------------------------------------------
# Section text
# --------------------------------------------------------------------------------------

# What each known `span` class puts in front of its content in plain text.
_SPAN_TEXT = {
    "EnSpace": " ",
    "EmSpace": " ",
    "ThinSpace": " ",
    "SpacedLeaders": " ",
    "DottedLeaders": " ... ",
    "DashedLeaders": " --- ",
    "UnderlinedLeaders": " ____ ",
    "SpecialFormatting": "",
}
_INLINE = {"i", "b", CAML_NS + "LabelledField"}
_BLOCK = {"p", "h1"}


def _local(tag: str) -> str:
    return tag.replace(CAML_NS, "caml:")


def _clean_line(text: str) -> str:
    return re.sub(r"[ \t\r\f\v ]+", " ", text).strip()


# Marks a <br/> inside the line being assembled. Not a character the archive's text uses.
_LINE_BREAK = "\x00"


class _TextWriter:
    """Collects plain-text blocks. `pending` is the line still being assembled."""

    def __init__(self) -> None:
        self.blocks: list[str] = []
        self.pending: list[str] = []

    def add(self, text: str) -> None:
        """Add text from the XML. A newline in the source is only whitespace."""
        self.pending.append(text.replace("\n", " "))

    def line_break(self) -> None:
        self.pending.append(_LINE_BREAK)

    def end_block(self) -> None:
        for part in "".join(self.pending).split(_LINE_BREAK):
            line = _clean_line(part)
            if line:
                self.blocks.append(line)
        self.pending = []


def _one_line(element) -> str:
    """Everything inside `element` as a single line."""
    writer = _TextWriter()
    _walk(element, writer)
    writer.end_block()
    return " ".join(writer.blocks)


def _walk(element, writer: _TextWriter) -> None:
    writer.add(element.text or "")
    for child in element:
        _emit(child, writer)
        writer.add(child.tail or "")


def _emit(element, writer: _TextWriter) -> None:
    tag = element.tag
    if tag in _BLOCK:
        writer.end_block()
        _walk(element, writer)
        writer.end_block()
    elif tag == "table":
        writer.end_block()
        writer.blocks.extend(_table_lines(element))
    elif tag == "br":
        writer.line_break()
    elif tag == "span":
        cls = element.get("class")
        if cls == "SmallCaps":
            writer.add(_one_line(element).upper())
        elif cls is None or cls in _SPAN_TEXT:
            writer.add(_SPAN_TEXT.get(cls, ""))
            _walk(element, writer)
        else:
            raise BuildError(f"unknown span class {cls!r}")
    elif tag in _INLINE:
        _walk(element, writer)
    elif tag == CAML_NS + "Fraction":
        numerator = element.find(CAML_NS + "Numerator")
        denominator = element.find(CAML_NS + "Denominator")
        if numerator is None or denominator is None or len(element) != 2:
            raise BuildError("fraction without exactly one numerator and one denominator")
        # The leading space keeps a mixed number readable: "1" then the fraction 1/2 reads
        # "1 1/2", not "11/2".
        writer.add(f" {_one_line(numerator)}/{_one_line(denominator)}")
    else:
        raise BuildError(f"unknown element <{_local(tag)}>")


def _table_lines(table) -> list[str]:
    """One line per table row, cells separated by " | "."""
    lines = []
    for child in table:
        if child.tag in ("colgroup", "col"):
            continue
        rows = list(child) if child.tag == "tbody" else [child]
        for row in rows:
            if row.tag != "tr":
                raise BuildError(f"unknown table element <{_local(row.tag)}>")
            cells = []
            for cell in row:
                if cell.tag != "td":
                    raise BuildError(f"unknown table row element <{_local(cell.tag)}>")
                cells.append(_one_line(cell))
            if any(cells):
                lines.append(" | ".join(cells))
    return lines


# Anything that still looks like a tag after conversion, whatever its name: "<i>", "</td>",
# "<caml:Fraction>", "<br/>". No Education Code text contains "<" at all.
_TAG_SHAPED = re.compile(r"</?[A-Za-z][A-Za-z0-9:_-]*(?:\s[^<>]*)?/?>")


def caml_to_text(xml: str) -> str:
    """Convert one section's CAML XML to plain text, one paragraph or table row per block.

    Raises BuildError on any element or span class not handled above, so a new kind of markup
    is reviewed by a person instead of being flattened into something misleading.
    """
    if "<!DOCTYPE" in xml or "<!ENTITY" in xml:
        raise BuildError("section XML declares a DOCTYPE or entity")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as error:
        raise BuildError(f"section XML does not parse: {error}") from error
    if root.tag != CAML_NS + "Content":
        raise BuildError(f"unexpected root element <{_local(root.tag)}>")

    writer = _TextWriter()
    _walk(root, writer)
    writer.end_block()
    text = "\n\n".join(writer.blocks)
    if not text:
        raise BuildError("section has no text")
    if _TAG_SHAPED.search(text) or "&lt;" in text:
        raise BuildError("markup survived conversion")
    return text


# --------------------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------------------

def _iso(month: str, day: str, year: str) -> str:
    return datetime.date(int(year), MONTHS.index(month) + 1, int(day)).isoformat()


def stated_effective_date(history: str | None) -> str | None:
    """The effective date a history note states, when it states exactly one.

    Used only where the table's own effective-date column is empty. Wherever both exist in
    the December 2026 archive (96,022 versions across all codes) they agree.
    """
    dates = set()
    for statement in re.split(r"\s{2,}", (history or "").strip()):
        match = _EFFECTIVE.search(statement)
        if match:
            dates.add(_iso(*match.groups()))
    return next(iter(dates)) if len(dates) == 1 else None


def _is_routine(statement: str) -> bool:
    for pattern in _ROUTINE:
        match = pattern.match(statement)
        if match:
            rest = statement[match.end(1):] if match.lastindex else ""
            return not _HEDGE.search(rest)
    return False


def history_dates(history: str | None) -> dict:
    """Read what a history note says about when the version applies.

    Returns operative_date, inoperative_date and repeal_date (YYYY-MM-DD or None) for
    statements that give one plain date for the whole section, and read_history, which is
    True when the note holds any statement that is neither such a date nor a known routine
    line: a condition, a date for only part of the section, a pointer to another version, or
    a wording this function has never seen. `history` must still have its original spacing,
    because statements are separated by runs of spaces.
    """
    found: dict[str, set[str]] = {name: set() for name, _ in _PLAIN_STATEMENTS}
    read_history = False
    for statement in re.split(r"\s{2,}", (history or "").strip()):
        if not statement or _is_routine(statement):
            continue
        for name, pattern in _PLAIN_STATEMENTS:
            match = pattern.match(statement)
            # The hedge check covers what follows the date: "..., or sooner as prescribed".
            if match and not _HEDGE.search(statement[match.end(3):]):
                found[name].add(_iso(*match.groups()))
                break
        else:
            read_history = True
    result: dict = {}
    for name, dates in found.items():
        # Two different dates of one kind cannot both be right for the whole section.
        result[name] = next(iter(dates)) if len(dates) == 1 else None
        read_history = read_history or len(dates) > 1
    result["read_history"] = read_history
    return result


def text_states_timing(text: str) -> bool:
    """True when a section's own text speaks about when it starts, stops or is repealed."""
    return bool(_TEXT_TIMING.search(text.replace("\n", " ")))


# --------------------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------------------

def section_key(section: str):
    """Rough numeric sort key for section numbers such as "313" and "49423.5.1".

    Only for sections the table of contents does not place. The Legislature's own order is
    neither this nor decimal order (it has 14002.05 before 14002.1, and 35735.9 before
    35735.10), so index.json follows the table of contents instead.
    """
    return tuple(int(part) for part in section.split("."))


def toc_order(toc_nodes: list[dict], sections) -> list[str]:
    """Every section number once, in table-of-contents order, then any the contents omit."""
    ordered, seen = [], set()
    for node in toc_nodes:
        for section in node["sections"]:
            if section in sections and section not in seen:
                seen.add(section)
                ordered.append(section)
    return ordered + sorted((s for s in sections if s not in seen), key=section_key)


def _normalize_section(raw: str) -> str:
    section = raw.strip().rstrip(".")
    if not re.fullmatch(r"\d+(\.\d+){0,2}", section):
        raise BuildError(f"section number {raw!r} is not digits separated by dots")
    return section


def _toc_heading(heading: str):
    """Split "CHAPTER 3. Certificated Employees [44420. - 44671.]" into heading and range."""
    match = re.fullmatch(r"(.*?)\s*\[\s*([\d.]*?)\.?\s*-\s*([\d.]*?)\.?\s*\]\s*", heading)
    if not match:
        return _clean_line(heading), None
    first, last = match.group(2), match.group(3)
    return _clean_line(match.group(1)), ([first, last] if first and last else None)


def read_archive_headers(path: str | None) -> dict:
    """ETag and Last-Modified from the header file corpus/fetch.sh saves beside the archive."""
    found = {"etag": None, "last_modified": None, "url": None}
    if not path:
        return found
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            name, _, value = line.partition(":")
            name, value = name.strip().lower(), value.strip()
            if name == "etag":
                found["etag"] = value
            elif name == "last-modified":
                found["last_modified"] = value
            elif name == "x-archive-url":
                found["url"] = value
    return found


def _files_beside(out_dir: str, slug: str) -> int:
    """Count files under out_dir that this build neither writes nor replaces."""
    count = 0
    for root, directories, files in os.walk(out_dir):
        if root == out_dir:
            directories[:] = [d for d in directories if d not in (slug, f".building-{slug}")]
            files = [name for name in files if name != "meta.json"]
        count += len(files)
    return count


def build(archive_path: str, out_dir: str, code: str, *, headers: dict | None = None,
          previous_count: int | None = None, file_limit: int = STATIC_FILE_LIMIT,
          min_placed_fraction: float = MIN_PLACED_FRACTION,
          now: datetime.datetime | None = None) -> dict:
    """Write the static files for `code` and return the meta record. Raises BuildError."""
    headers = headers or {}
    now = now or datetime.datetime.now(datetime.timezone.utc)
    slug = code.lower()

    with zipfile.ZipFile(archive_path) as archive:
        names = set(archive.namelist())

        code_names = {row[0]: row[1] for row in parse_table(
            archive.read("CODES_TBL.dat"), CODES_COLUMNS, "CODES_TBL.dat", 0, None)}
        if code not in code_names:
            raise BuildError(f"code {code} is not in CODES_TBL.dat")
        # "Education Code - EDC" -> "Education Code"
        code_name = re.sub(r"\s*-\s*" + re.escape(code) + r"\s*$", "", code_names[code])

        # Table of contents: one node per heading, keyed by its tree path.
        nodes = {}
        for row in parse_table(archive.read("LAW_TOC_TBL.dat"), TOC_COLUMNS,
                               "LAW_TOC_TBL.dat", TOC_CODE, code):
            heading, section_range = _toc_heading(row[TOC_HEADING] or "")
            nodes[row[TOC_TREEPATH]] = {
                "path": row[TOC_TREEPATH],
                "level": int(row[TOC_LEVEL]),
                "sequence": int(row[TOC_SEQUENCE]),
                "heading": heading,
                "range": section_range,
                "sections": [],
            }

        def breadcrumb(path: str | None) -> list[str]:
            if path is None:
                return []
            parts = path.split(".")
            trail = []
            for depth in range(1, len(parts) + 1):
                node = nodes.get(".".join(parts[:depth]))
                if node:
                    trail.append(node["heading"])
            return trail

        # Which heading each section row sits under, and the order of sections within it.
        path_of_row = {}
        ordered = []
        for row in parse_table(archive.read("LAW_TOC_SECTIONS_TBL.dat"), TOC_SECTION_COLUMNS,
                               "LAW_TOC_SECTIONS_TBL.dat", TS_CODE, code):
            path_of_row[row[TS_ID]] = row[TS_TREEPATH]
            ordered.append((row[TS_TREEPATH], float(row[TS_ORDER] or 0),
                            _normalize_section(row[TS_NUM])))
        for path, _, section in sorted(ordered, key=lambda item: (item[0], item[1])):
            node = nodes.get(path)
            if node is not None and section not in node["sections"]:
                node["sections"].append(section)

        # Sections: group every row under its section number.
        sections: dict[str, list[dict]] = {}
        versions_without_heading = 0
        rows = parse_table(archive.read("LAW_SECTION_TBL.dat"), SECTION_COLUMNS,
                           "LAW_SECTION_TBL.dat", SEC_CODE, code)
        for row in rows:
            row_id = row[SEC_ID]
            section = _normalize_section(row[SEC_NUM] or "")
            lob = row[SEC_LOB]
            if not lob or lob not in names:
                raise BuildError(f"{row_id}: text file {lob!r} is not in the archive")
            try:
                text = caml_to_text(archive.read(lob).decode("utf-8"))
            except BuildError as error:
                raise BuildError(f"{row_id}: {error}") from error
            raw_history = (row[SEC_HISTORY] or "").replace("\n", "   ")
            history = _clean_line(raw_history)
            effective = row[SEC_EFFECTIVE]
            if effective is not None:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", effective):
                    raise BuildError(f"{row_id}: effective date {effective!r} is not a timestamp")
                effective = effective[:10]
            else:
                effective = stated_effective_date(raw_history)
            path = path_of_row.get(row_id)
            if path is None or path not in nodes:
                versions_without_heading += 1
            version = {
                "id": row_id,
                "effective_date": effective,
                **history_dates(raw_history),
                "read_text": text_states_timing(text),
                "history": history,
                "hierarchy": breadcrumb(path),
                "text": text,
            }
            sections.setdefault(section, []).append(version)

    if not sections:
        raise BuildError(f"no sections found for {code}")
    placed = {section for node in nodes.values() for section in node["sections"]}
    placed_count = len(placed & sections.keys())
    if placed_count < len(sections) * min_placed_fraction:
        raise BuildError(
            f"the table of contents places only {placed_count} of {len(sections)} sections "
            f"under a heading (at least {min_placed_fraction:.0%} required)")
    # Everything Cloudflare will upload from out_dir: this code's section files, its
    # index.json and toc.json, meta.json, and whatever else already sits beside them
    # (the landing page, another code's folder).
    file_count = len(sections) + 3 + _files_beside(out_dir, slug)
    if file_count > file_limit:
        raise BuildError(f"{file_count} files exceeds the static file limit of {file_limit}")
    if previous_count is not None:
        floor = previous_count * (1 - MAX_SECTION_DROP_FRACTION)
        if len(sections) < floor:
            raise BuildError(
                f"{len(sections)} sections is more than {MAX_SECTION_DROP_FRACTION:.0%} below "
                f"the previous publish ({previous_count})")

    source = {
        "publisher": "California Legislative Counsel",
        "archive_url": headers.get("url"),
        "archive_last_modified": headers.get("last_modified"),
        "archive_etag": headers.get("etag"),
    }

    # Write into a scratch directory first so a refused build leaves the old files in place.
    os.makedirs(out_dir, exist_ok=True)
    final_dir = os.path.join(out_dir, slug)
    work_dir = os.path.join(out_dir, f".building-{slug}")
    if os.path.isdir(work_dir):
        shutil.rmtree(work_dir)
    os.makedirs(work_dir)

    def write(directory: str, name: str, payload) -> None:
        with open(os.path.join(directory, name), "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))

    try:
        toc_nodes = sorted(nodes.values(), key=lambda node: node["sequence"])
        ordered_sections = toc_order(toc_nodes, sections)
        for section in ordered_sections:
            versions = sorted(sections[section], key=lambda v: (v["effective_date"] or "", v["id"]))
            write(work_dir, f"{section}.json", {
                "schema": SCHEMA_VERSION,
                "code": code,
                "code_name": code_name,
                "section": section,
                "url": OFFICIAL_SECTION_URL.format(code=code, section=section),
                "versions": versions,
                "source": source,
            })
        write(work_dir, "index.json", {
            "schema": SCHEMA_VERSION, "code": code, "code_name": code_name,
            "sections": ordered_sections, "source": source,
        })
        write(work_dir, "toc.json", {
            "schema": SCHEMA_VERSION, "code": code, "code_name": code_name,
            "nodes": [{key: node[key] for key in ("path", "level", "heading", "range", "sections")}
                      for node in toc_nodes],
            "source": source,
        })

        if os.path.isdir(final_dir):
            strangers = [name for name in os.listdir(final_dir) if not name.endswith(".json")]
            if strangers:
                raise BuildError(f"{final_dir} holds files this build did not write: {strangers[:5]}")
            shutil.rmtree(final_dir)
        os.rename(work_dir, final_dir)
    finally:
        if os.path.isdir(work_dir):
            shutil.rmtree(work_dir)

    meta = {
        "schema": SCHEMA_VERSION,
        "built_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source,
        "license": ("Public domain. California Government Code section 10248.5: the State "
                    "retains no copyright or other proprietary interest in this information."),
        "codes": {
            code: {
                "name": code_name,
                "path": f"/{slug}/",
                "sections": len(sections),
                "versions": len(rows),
                "sections_with_several_versions": sum(1 for v in sections.values() if len(v) > 1),
                "versions_without_heading": versions_without_heading,
                "versions_marked_read_history": sum(
                    v["read_history"] for group in sections.values() for v in group),
                "versions_marked_read_text": sum(
                    v["read_text"] for group in sections.values() for v in group),
                "toc_nodes": len(nodes),
            }
        },
    }
    write(out_dir, "meta.json", meta)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("archive", help="path to pubinfo_<year>.zip")
    parser.add_argument("out_dir", help="directory Cloudflare serves, e.g. cloudflare/public")
    parser.add_argument("--code", default="EDC", help="law code to build (default EDC)")
    parser.add_argument("--headers", help="header file saved by corpus/fetch.sh")
    parser.add_argument("--previous-count", type=int,
                        help="section count of the previous publish, to catch a sharp fall")
    args = parser.parse_args(argv)
    try:
        meta = build(args.archive, args.out_dir, args.code.upper(),
                     headers=read_archive_headers(args.headers),
                     previous_count=args.previous_count)
    except BuildError as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 1
    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
