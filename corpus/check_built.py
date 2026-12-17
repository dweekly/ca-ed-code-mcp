#!/usr/bin/env python3
"""Refuse to deploy a public directory that corpus/build.py has not filled.

A fresh checkout has only the landing page under cloudflare/public. Deploying that would
replace the live site with one where every lookup fails. `npm run deploy` runs this first.

    python3 corpus/check_built.py cloudflare/public
"""

from __future__ import annotations

import json
import os
import sys

from build import MIN_PLACED_FRACTION, MIN_SECTIONS

# Files build.py writes into a code's folder besides the section files.
NON_SECTION_FILES = {"index.json", "toc.json"}


def _toc_problems(folder: str, code: str, entry: dict, listed: list[str],
                  min_placed: float) -> list[str]:
    try:
        with open(os.path.join(folder, "toc.json"), encoding="utf-8") as handle:
            nodes = json.load(handle)["nodes"]
        placed = {section for node in nodes for section in node["sections"]}
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [f"{code}: toc.json is missing or unreadable ({error.__class__.__name__})"]
    found = []
    if len(nodes) != entry["toc_nodes"]:
        found.append(f"{code}: meta.json says {entry['toc_nodes']} headings, "
                     f"toc.json holds {len(nodes)}")
    missing = placed - set(listed)
    if missing:
        found.append(f"{code}: toc.json names {len(missing)} sections that have no file")
    # A floor that does not depend on anything the build itself reported.
    if len(placed & set(listed)) < len(listed) * min_placed:
        found.append(f"{code}: toc.json places only {len(placed & set(listed))} of "
                     f"{len(listed)} sections (at least {min_placed:.0%} required)")
    # Sections the contents do not place are counted by the build, one version at a time.
    unplaced = len(set(listed) - placed)
    if unplaced > entry["versions_without_heading"]:
        found.append(f"{code}: toc.json places {len(placed)} of {len(listed)} sections; "
                     f"meta.json allows for {entry['versions_without_heading']} unplaced")
    return found


def problems(out_dir: str, min_sections: dict | None = None,
             min_placed: float = MIN_PLACED_FRACTION) -> list[str]:
    """Reasons `out_dir` is not a complete build. An empty list means it is.

    `min_sections` maps a code to the fewest sections it may have (default MIN_SECTIONS).
    """
    min_sections = MIN_SECTIONS if min_sections is None else min_sections
    try:
        with open(os.path.join(out_dir, "meta.json"), encoding="utf-8") as handle:
            codes = json.load(handle)["codes"]
    except (OSError, ValueError, KeyError) as error:
        return [f"meta.json is missing or unreadable ({error.__class__.__name__})"]
    if not codes:
        return ["meta.json lists no codes"]
    found = []
    for code, entry in codes.items():
        folder = os.path.join(out_dir, entry["path"].strip("/"))
        try:
            with open(os.path.join(folder, "index.json"), encoding="utf-8") as handle:
                listed = json.load(handle)["sections"]
            on_disk = {name[:-5] for name in os.listdir(folder)
                       if name.endswith(".json") and name not in NON_SECTION_FILES}
        except (OSError, ValueError, KeyError) as error:
            found.append(f"{code}: index.json is missing or unreadable ({error.__class__.__name__})")
            continue
        if len(listed) < min_sections.get(code, 1):
            found.append(f"{code}: {len(listed)} sections is fewer than the "
                         f"{min_sections.get(code, 1)} a complete build has")
        if len(listed) != entry["sections"]:
            found.append(f"{code}: meta.json says {entry['sections']} sections, "
                         f"index.json lists {len(listed)}")
        if on_disk != set(listed):
            found.append(f"{code}: {len(on_disk ^ set(listed))} section files do not match index.json")
        found.extend(_toc_problems(folder, code, entry, listed, min_placed))
    return found


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    found = problems(args[0])
    for problem in found:
        print(f"NOT BUILT: {problem}", file=sys.stderr)
    if found:
        print("Run corpus/build.py first (see README.md).", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
