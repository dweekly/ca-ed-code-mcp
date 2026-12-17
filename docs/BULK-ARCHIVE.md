# Serve the Education Code from the Legislature's bulk archive

Stage: prototype. Tracking issue: [#3](https://github.com/dweekly/ca-ed-code-mcp/issues/3).

## Problem

The worker fetched one page from leginfo.legislature.ca.gov per lookup and cached it in
Workers KV. The Legislature's website now refuses those requests, so every lookup fails. The
design also needed a rate limit to protect both the upstream site and the account's shared KV
quota.

## Plan

The Legislature publishes the whole of the California Codes as a weekly archive
(`pubinfo_<year>.zip`) at downloads.leginfo.legislature.ca.gov. Government Code 10248.5 places
that information in the public domain.

- `corpus/build.py` turns the archive into one JSON file per Education Code section number,
  plus a table of contents and a `meta.json` describing the archive it came from.
- Cloudflare serves those files as static assets. Static asset requests are free and do not
  run the worker, so they need no rate limit.
- The worker keeps the `fetch_ed_code` MCP tool at `/sse`. It reads the same static files.
- A weekly GitHub Actions job downloads the archive, rebuilds and redeploys.

## Decisions (David, 2026-12-17)

- Education Code only. The build takes the code as an argument.
- Plain URLs plus the existing MCP tool at the same address.
- The weekly job runs on a GitHub-hosted runner.
- Status: keep the parsed dates, and warn on anything unknown. A history statement that is
  not a plain date or a known routine line sends the reader to the note, and a second flag
  marks a section whose own text speaks about its start, end or repeal. Chosen over
  publishing only the effective date, or only text and notes.
- The weekly job commits a record of each publish, which also keeps its schedule enabled.
- Merge and deploy once the checks pass.
- After a further review escalation: add the guards against a cut-off archive (contents
  coverage floor, minimum section count, publish record written on a retry), then ship
  without waiting for a clean review verdict. Wordings the text warning misses are a stated
  limit, tracked in the roadmap.

## What the data requires

- A section number can have several versions. The archive marks every row active and never
  says which version prevails, so every version is served with its history note.
- The archive includes text that is not in effect yet. Each version carries its effective date
  and any operative, inoperative or repeal date its history note states plainly, and the MCP
  tool labels versions whose dates are in the future.
- History notes also carry conditions, dates for part of a section and pointers to another
  version. Those are not turned into dates. The version is marked `read_history` and the
  MCP tool tells the reader to read the note. The rule is a list of what is known to be
  harmless, so an unfamiliar wording is marked too.
- Some sections state their own start, end or repeal only in their text, and the archive
  still publishes sections that are repealed by their own terms. Those versions are marked
  `read_text`.
- Section numbers have no reliable numeric order (14002.05 precedes 14002.1, and 35735.9
  precedes 35735.10), so `index.json` follows the Legislature's table of contents.

## Exit checks

Run from the repo root.

```bash
python3 -m unittest discover -s corpus -v          # build logic, including refusals
(cd cloudflare && npm run typecheck && npm run test:ci)
corpus/fetch.sh /tmp/pubinfo                        # downloads the current archive
python3 corpus/build.py /tmp/pubinfo/pubinfo.zip cloudflare/public --code EDC \
  --headers /tmp/pubinfo/pubinfo.headers
python3 corpus/check_built.py cloudflare/public    # the guard `npm run deploy` runs first
(cd cloudflare && npx wrangler dev --local)         # then, in another shell:
cloudflare/verify.sh http://localhost:8787          # static files and the MCP tool
cloudflare/verify.sh                                # the same checks against the live site
```

The build refuses to publish when a section has no text, when markup survives conversion, when
the output exceeds Cloudflare's static file limit, or when the section count falls sharply
against the previous publish.

## Out of scope

- Codes other than the Education Code.
- Changing the MCP transport or protocol version the worker reports.
- A Claude skill that points at the URLs.
- Deleting the two unused KV namespaces.
- The local Python server under `src/`, which still fetches the website directly.

These are tracked in [ROADMAP.md](../ROADMAP.md).
