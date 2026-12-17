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

# Files build.py writes into a code's folder besides the section files.
NON_SECTION_FILES = {"index.json", "toc.json"}


def problems(out_dir: str) -> list[str]:
    """Reasons `out_dir` is not a complete build. An empty list means it is."""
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
        if len(listed) != entry["sections"]:
            found.append(f"{code}: meta.json says {entry['sections']} sections, "
                         f"index.json lists {len(listed)}")
        if on_disk != set(listed):
            found.append(f"{code}: {len(on_disk ^ set(listed))} section files do not match index.json")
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
