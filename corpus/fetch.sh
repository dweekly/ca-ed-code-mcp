#!/usr/bin/env bash
# Download the Legislature's newest bulk archive.
#
# Usage: corpus/fetch.sh DEST_DIR [KNOWN_ETAG]
#
# Writes DEST_DIR/pubinfo.zip and DEST_DIR/pubinfo.headers (the archive's ETag, Last-Modified
# and URL, read by corpus/build.py --headers). If KNOWN_ETAG equals the server's ETag the
# archive has not changed, so nothing is downloaded.
#
# Prints "status=downloaded" or "status=unchanged" and "etag=<value>", and appends both to
# $GITHUB_OUTPUT when that is set.
set -euo pipefail

BASE="https://downloads.leginfo.legislature.ca.gov"
dest="${1:?usage: fetch.sh DEST_DIR [KNOWN_ETAG]}"
known="${2:-}"
mkdir -p "$dest"

report() {
  echo "$1"
  if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "$1" >> "$GITHUB_OUTPUT"; fi
}

# Archives are named for the odd year that opens each two-year session (pubinfo_2027.zip
# covers 2027-28), so the newest is the highest year in the directory listing.
name=$(curl -fsS --retry 3 -m 60 "$BASE/" | grep -o 'pubinfo_[0-9]\{4\}\.zip' | sort -u | tail -1)
if [ -z "$name" ]; then
  echo "no pubinfo_<year>.zip found in the listing at $BASE/" >&2
  exit 1
fi
url="$BASE/$name"

head=$(curl -fsSI --retry 3 -m 60 "$url" | tr -d '\r')
etag=$(printf '%s\n' "$head" | awk 'tolower($1) == "etag:" { print $2 }')
modified=$(printf '%s\n' "$head" | sed -n 's/^[Ll]ast-[Mm]odified: //p')
size=$(printf '%s\n' "$head" | awk 'tolower($1) == "content-length:" { print $2 }')
if [ -z "$etag" ] || [ -z "$size" ]; then
  echo "no ETag or Content-Length for $url" >&2
  exit 1
fi

report "etag=$etag"
if [ -n "$known" ] && [ "$known" = "$etag" ]; then
  echo "$name is unchanged since the last publish"
  report "status=unchanged"
  exit 0
fi

# Download to a scratch name and resume across retries. A leftover partial file from an
# earlier run could belong to a different archive, so start clean.
part="$dest/pubinfo.zip.part"
: > "$part"
curl -fS --retry 8 --retry-all-errors --retry-delay 5 -C - -m 7200 -o "$part" "$url"

got=$(wc -c < "$part" | tr -d ' ')
if [ "$got" != "$size" ]; then
  echo "downloaded $got bytes of $name, expected $size" >&2
  exit 1
fi
mv "$part" "$dest/pubinfo.zip"
printf 'etag: %s\nlast-modified: %s\nx-archive-url: %s\n' "$etag" "$modified" "$url" > "$dest/pubinfo.headers"
echo "downloaded $name ($size bytes, last modified $modified)"
report "status=downloaded"
