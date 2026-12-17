# California Education Code as JSON, with an MCP tool

Every section of the California Education Code as a plain JSON file, rebuilt weekly from the
California Legislature's public bulk data and served from Cloudflare. An MCP tool at the same
address returns the same text for AI assistants.

Stage: prototype. Unofficial copy; not legal advice.

## Use it

Live at `https://ca-ed-code-mcp.david-5bf.workers.dev`.

| URL | What it returns |
| --- | --- |
| `/edc/<section>.json` | One section, e.g. `/edc/44000.json` or `/edc/44238.5.json` |
| `/edc/toc.json` | Table of contents: every heading with the sections under it |
| `/edc/index.json` | Every section number, in the Legislature's table-of-contents order |
| `/meta.json` | Which archive this copy was built from, and when |
| `/sse` | MCP endpoint with one tool, `fetch_ed_code` |

The JSON files need no key and have no rate limit. Cloudflare serves them as static files
without running any code.

```bash
curl https://ca-ed-code-mcp.david-5bf.workers.dev/edc/44000.json
```

For an MCP client such as Claude Desktop:

```json
{
  "mcpServers": {
    "ca-ed-code": {
      "transport": "sse",
      "url": "https://ca-ed-code-mcp.david-5bf.workers.dev/sse"
    }
  }
}
```

## Read this before relying on a section

- **A section number can have several versions.** `versions` lists all of them. The
  Legislature's data marks every row active and never says which one applies, so each version
  carries its `history` note. Typical case: one version that ends on a date and another that
  starts on it.
- **Some text is not in effect yet.** New law appears in the archive months before its start
  date, and the text it replaces disappears. Compare `effective_date`, `operative_date`,
  `inoperative_date` and `repeal_date` with today's date. The MCP tool does this comparison
  and prints a status line.
- **A `null` date is not a promise.** The dates are filled only when the history note states
  one plain date for the whole section. Two flags cover the rest:
  - `read_history` is true when the note holds anything besides plain dates and routine
    enactment lines: a condition, a date for one subdivision, a pointer to another version,
    or a wording the build has never seen. 305 of 11,704 versions.
  - `read_text` is true when the section's own text speaks about when it starts, stops or is
    repealed, which the history note does not always repeat. 364 versions.
- **The Legislature's data keeps some dead text.** Section 17070.53 says it is repealed as
  of January 1, 2016, and is still published as active. Nothing here removes such sections;
  `read_text` is what marks them.
- **The flags have limits.** `read_text` is a nearness test on the wording, not a reading
  of the sentence, so it sometimes marks a section that is fine and misses one that is not.
  A sunset written in one section for its whole article ("This article shall remain in
  effect only until...") is flagged on that section only, not on its neighbors. A date that
  applies to one subdivision or one reporting duty is not flagged.
- **The copy can be up to a week old, or older if the refresh job stops.** `source` in every
  file says which archive it came from. The MCP tool warns when the archive is over 21 days old.

A section file looks like this:

```json
{
  "schema": 1,
  "code": "EDC",
  "code_name": "Education Code",
  "section": "313",
  "url": "https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=EDC&sectionNum=313.",
  "versions": [
    {
      "id": "EDC313.20266192",
      "effective_date": "2026-09-27",
      "operative_date": null,
      "inoperative_date": "2027-07-01",
      "repeal_date": "2028-01-01",
      "read_history": false,
      "read_text": true,
      "history": "Amended by Stats. 2026, Ch. 619, Sec. 2. (AB 2555) Effective September 27, 2026. Inoperative July 1, 2027, by its own provisions. ...",
      "hierarchy": ["TITLE 1. GENERAL EDUCATION CODE PROVISIONS", "..."],
      "text": "(a) Each school district that has one or more pupils who are English learners ..."
    }
  ],
  "source": {
    "publisher": "California Legislative Counsel",
    "archive_url": "https://downloads.leginfo.legislature.ca.gov/pubinfo_2027.zip",
    "archive_last_modified": "Mon, 14 Dec 2026 05:22:27 GMT",
    "archive_etag": "\"800d547-662913a3b2ac0\""
  }
}
```

`effective_date` comes from the archive's own column, or from the history note when the
column is empty and the note states one. `operative_date`, `inoperative_date` and
`repeal_date` are read from the history note. The note itself is always there to check.

## How it works

1. The Legislature publishes all 30 California codes in `pubinfo_<year>.zip` at
   [downloads.leginfo.legislature.ca.gov](https://downloads.leginfo.legislature.ca.gov/) and
   rebuilds it every Sunday. Government Code section 10248.5 places it in the public domain.
2. `corpus/fetch.sh` downloads the newest archive, or skips the download when its ETag matches
   what is already live.
3. `corpus/build.py` writes one JSON file per Education Code section number, plus the index,
   table of contents and `meta.json`, into `cloudflare/public/`. It refuses to write anything
   if it meets markup it does not know, a section with no text, a table of contents that
   places under 95% of the sections, more files than Cloudflare's limit, or a sharp fall in
   the number of sections.
4. `npm run deploy` uploads `cloudflare/public/` as static files with the worker in
   `cloudflare/src/`. The worker runs only for `/sse`.
5. `.github/workflows/refresh.yml` runs steps 2 to 4 every Monday, runs
   `cloudflare/verify.sh` against the live site, and commits one line about each new
   publish to `corpus/publish-log.jsonl`. That commit also keeps the schedule alive: GitHub disables
   scheduled workflows in a public repository after 60 days without activity.

## Develop

```bash
# Build script: standard library only
python3 -m venv .venv
.venv/bin/python -m unittest discover -s corpus -v

# Worker
cd cloudflare
npm ci
npm run typecheck
npm run test:ci
```

Build from the real archive (134 MB download) and check a local server:

```bash
corpus/fetch.sh /tmp/pubinfo
.venv/bin/python corpus/build.py /tmp/pubinfo/pubinfo.zip cloudflare/public \
  --code EDC --headers /tmp/pubinfo/pubinfo.headers
cd cloudflare && npx wrangler dev --local      # serves http://localhost:8787
./verify.sh http://localhost:8787               # in another shell
```

On macOS, `wrangler dev` 4.173.1 exited with `spawn EBADF` when `public/` held all 11,636
files, and started normally with `--assets` pointed at a folder holding a handful of them.

## Deploy

The weekly workflow deploys by itself. It needs two repository secrets:
`CLOUDFLARE_API_TOKEN`, a token allowed to edit Workers scripts on the account, and
`CLOUDFLARE_ACCOUNT_ID`. Run it by hand from the Actions tab with **force** ticked to redeploy
after a code change.

To deploy from a laptop: build as above, then `cd cloudflare && npm run deploy` and
`./verify.sh`. `npm run deploy` first runs `corpus/check_built.py`, which refuses when
`public/` does not hold a complete build: fewer than 10,000 Education Code sections, files
that do not match the index, or a table of contents that is missing or cut short.

Each request to `/sse` writes one `mcp_request` line to Workers Logs with the caller's
network, client name, tool and section. Read them in the Cloudflare dashboard or with
`npx wrangler tail ca-ed-code-mcp --format=json`.

## Documents

- [Bulk archive plan](docs/BULK-ARCHIVE.md): why and how the service moved to the Legislature's bulk archive, with exit checks (updated 2026-12-17; update when: the data source, hosting or scope changes)
- [Roadmap](ROADMAP.md): what is next, and the shortcuts taken at prototype stage (updated 2026-12-17; update when: an item ships or a new shortcut is taken)
- [Local deployment](LOCAL_DEPLOYMENT.md): running the older local Python server under `src/` (updated 2025-06-01; update when: the Python server changes or is removed)
- [Agent notes](AGENTS.md): development notes for the older local Python server (updated 2025-06-01; update when: the Python server changes or is removed)

The Python server under `src/` is the original local version. It fetches pages from the
Legislature's website one at a time and is not what runs at the live address.

## License

Code: MIT, see [LICENSE](LICENSE). Statute text: public domain under California Government
Code section 10248.5.
