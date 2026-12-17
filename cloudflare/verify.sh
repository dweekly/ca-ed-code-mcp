#!/usr/bin/env bash
# Check a running copy of the service end to end. Exits non-zero if any check fails.
#
# Usage: cloudflare/verify.sh [BASE_URL] [EXPECTED_ETAG] [EXPECTED_BUILT_AT]
#   BASE_URL           default https://ca-ed-code-mcp.david-5bf.workers.dev
#                      (use http://localhost:8787 against `wrangler dev`)
#   EXPECTED_ETAG      if given, /meta.json must report this archive ETag
#   EXPECTED_BUILT_AT  if given, /meta.json must report this built_at. After a deploy this
#                      is what shows the new files are the ones being served, since a
#                      redeploy of an unchanged archive keeps the same ETag.
set -u

BASE="${1:-https://ca-ed-code-mcp.david-5bf.workers.dev}"
EXPECTED_ETAG="${2:-}"
EXPECTED_BUILT_AT="${3:-}"
failures=0

pass() { echo "ok    $1"; }
fail() { echo "FAIL  $1"; failures=$((failures + 1)); }
check() { # check NAME ACTUAL EXPECTED ; an empty ACTUAL always fails
  if [ -n "$2" ] && [ "$2" = "$3" ]; then pass "$1"; else fail "$1 (got '$2', expected '$3')"; fi
}
json() { # json FILE PYTHON_EXPRESSION_OVER_d
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$1" "$2" 2>/dev/null
}
rpc() { # rpc OUTFILE JSON_BODY ; prints the HTTP status
  curl -sS -m 30 -o "$1.raw" -w '%{http_code}' -X POST "$BASE/sse" \
    -H 'Content-Type: application/json' -H 'Accept: text/event-stream' -d "$2"
  sed -n 's/^data: //p' "$1.raw" > "$1"
}

tmp=$(mktemp -d)
trap 'rm -r "$tmp"' EXIT

# --- static files -----------------------------------------------------------------------
check "meta.json status" "$(curl -sS -m 30 -o "$tmp/meta.json" -w '%{http_code}' "$BASE/meta.json")" 200
sections=$(json "$tmp/meta.json" 'd["codes"]["EDC"]["sections"]')
if [ "${sections:-0}" -gt 10000 ]; then pass "meta.json reports $sections sections"; else fail "meta.json section count '$sections'"; fi
if [ -n "$EXPECTED_ETAG" ]; then
  check "meta.json archive ETag" "$(json "$tmp/meta.json" 'd["source"]["archive_etag"]')" "$EXPECTED_ETAG"
fi
if [ -n "$EXPECTED_BUILT_AT" ]; then
  check "meta.json built_at" "$(json "$tmp/meta.json" 'd["built_at"]')" "$EXPECTED_BUILT_AT"
fi

check "section 44000 status" "$(curl -sS -m 30 -o "$tmp/44000.json" -w '%{http_code}' "$BASE/edc/44000.json")" 200
check "section 44000 number" "$(json "$tmp/44000.json" 'd["section"]')" 44000
check "section 44000 has text" "$(json "$tmp/44000.json" 'len(d["versions"][0]["text"]) > 20')" True
check "section 44000 has a history note" "$(json "$tmp/44000.json" 'len(d["versions"][0]["history"]) > 5')" True
check "section 44000 carries the date fields" "$(json "$tmp/44000.json" 'sorted(k for k in d["versions"][0] if k.endswith("_date") or k.startswith("read_"))')" "['effective_date', 'inoperative_date', 'operative_date', 'read_history', 'read_text', 'repeal_date']"
check "a section number with a decimal is served" "$(curl -sS -m 30 -o /dev/null -w '%{http_code}' "$BASE/edc/44238.5.json")" 200

check "index.json status" "$(curl -sS -m 30 -o "$tmp/index.json" -w '%{http_code}' "$BASE/edc/index.json")" 200
check "index.json matches meta.json" "$(json "$tmp/index.json" 'len(d["sections"])')" "$sections"
check "toc.json status" "$(curl -sS -m 30 -o "$tmp/toc.json" -w '%{http_code}' "$BASE/edc/toc.json")" 200
check "toc.json has headings" "$(json "$tmp/toc.json" 'len(d["nodes"]) > 100')" True
# Same rule as corpus/check_built.py: every section the contents name has a file, and no
# more sections are left unplaced than the build counted.
check "toc.json agrees with index.json" "$(python3 -c '
import json, sys
meta, index, toc = (json.load(open(path)) for path in sys.argv[1:4])
listed = set(index["sections"])
placed = {s for node in toc["nodes"] for s in node["sections"]}
allowed = meta["codes"]["EDC"]["versions_without_heading"]
print(placed <= listed and len(listed - placed) <= allowed and len(placed) >= 0.95 * len(listed))' "$tmp/meta.json" "$tmp/index.json" "$tmp/toc.json" 2>/dev/null)" True

check "missing section is a 404" "$(curl -sS -m 30 -o /dev/null -w '%{http_code}' "$BASE/edc/999999999.json")" 404
check "CORS header on a section" "$(curl -sS -m 30 -D - -o /dev/null "$BASE/edc/44000.json" | tr -d '\r' | awk 'tolower($1)=="access-control-allow-origin:"{print $2}')" "*"
check "landing page status" "$(curl -sS -m 30 -o /dev/null -w '%{http_code}' "$BASE/")" 200

# --- MCP endpoint -----------------------------------------------------------------------
check "initialize status" "$(rpc "$tmp/init" '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}')" 200
check "initialize names the server" "$(json "$tmp/init" 'd["result"]["serverInfo"]["name"]')" ca-ed-code-mcp

rpc "$tmp/list" '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' > /dev/null
check "tools/list offers fetch_ed_code" "$(json "$tmp/list" 'd["result"]["tools"][0]["name"]')" fetch_ed_code

rpc "$tmp/call" '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"fetch_ed_code","arguments":{"section":"44000"}}}' > /dev/null
check "fetch_ed_code 44000 succeeds" "$(json "$tmp/call" 'd["result"]["isError"]')" False
# The tool must return the same text the static file holds.
check "fetch_ed_code text matches the static file" \
  "$(python3 -c 'import json,sys; t=json.load(open(sys.argv[1]))["result"]["content"][0]["text"]; s=json.load(open(sys.argv[2]))["versions"][0]["text"]; print(s in t)' "$tmp/call" "$tmp/44000.json" 2>/dev/null)" True
check "fetch_ed_code names its source" "$(json "$tmp/call" '"Source: " in d["result"]["content"][0]["text"]')" True

rpc "$tmp/missing" '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"fetch_ed_code","arguments":{"section":"999999999"}}}' > /dev/null
check "unknown section is reported as an error" "$(json "$tmp/missing" 'd["result"]["isError"]')" True

rpc "$tmp/bad" '{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"fetch_ed_code","arguments":{"section":"../meta"}}}' > /dev/null
check "malformed section is rejected" "$(json "$tmp/bad" 'd["error"]["code"]')" -32602

echo
if [ "$failures" -eq 0 ]; then echo "All checks passed for $BASE"; else echo "$failures check(s) failed for $BASE"; exit 1; fi
