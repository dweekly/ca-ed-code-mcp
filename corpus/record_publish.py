#!/usr/bin/env python3
"""Append one line describing a publish to corpus/publish-log.jsonl.

The weekly refresh job runs this after the live site verifies, then commits the file. The
log shows what was published when. The commit is also repository activity, which GitHub
requires within every 60 days to keep a scheduled workflow enabled in a public repository.

    python3 corpus/record_publish.py cloudflare/public/meta.json corpus/publish-log.jsonl
"""

from __future__ import annotations

import json
import sys

# Counts copied from meta.json for each code. A jump in the two "marked" counts means the
# Legislature started using a wording the build does not recognize.
COUNTS = ("sections", "versions", "versions_marked_read_history", "versions_marked_read_text")


def record(meta: dict) -> dict:
    return {
        "published_at": meta["built_at"],
        "archive_last_modified": meta["source"]["archive_last_modified"],
        "archive_etag": meta["source"]["archive_etag"],
        "codes": {code: {name: entry[name] for name in COUNTS}
                  for code, entry in meta["codes"].items()},
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    with open(args[0], encoding="utf-8") as handle:
        line = json.dumps(record(json.load(handle)), separators=(",", ":"))
    with open(args[1], "a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
