# Roadmap

Stack-ranked. The top item is what to do next.

## Next

- **Keep the weekly job alive.** GitHub disables scheduled workflows in a public repository
  after 60 days without repository activity
  ([GitHub docs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows)).
  This repository is quiet for longer than that. Options: have the refresh job commit a small
  record of each publish, or move the schedule to a timer on a home server.
- **Make the rate limit on `/sse` work.** The Workers Rate Limiting binding is accepted on the
  free plan but did not limit anything in production on 2026-12-17: 352 requests in 80 seconds
  from one address, against a limit of 60 a minute, all succeeded. Find out why or replace it.
- **Report a real MCP protocol version** and support the current streamable HTTP transport.
  The worker reports `0.1.0`, which is not an MCP version.
- **A Claude skill** that points assistants at the plain URLs, so no MCP setup is needed.
- **More codes.** The build takes `--code`. All 30 codes hold 162,496 section numbers, which
  is more files than Cloudflare allows on any plan at one file per section, so this needs
  sections bundled by chapter or a different store.
- **Retire or rewire the local Python server** under `src/`. It still fetches the Legislature's
  website page by page.

## Hardening

Shortcuts taken at prototype stage.

- No alert when the weekly job fails beyond GitHub's own email to the repository owner.
- The landing page has no social preview image, icons or structured data.
- `CACHE` and `RATE_LIMIT`, two Workers KV namespaces the old design used, still exist in the
  Cloudflare account and are no longer bound to anything.
- `operative_date`, `inoperative_date` and `repeal_date` come from pattern matching on the
  history note. In the December 2026 archive the patterns read 29 wordings that state one
  plain date and set `read_history` on the other 98 that speak about operation, repeal or
  conditions. A new plain wording would be marked `read_history` until a pattern is added,
  and a note that limits a version without using any of the words the build looks for
  would not be marked at all.
- `fetchedAt` in the MCP tool's result is kept for callers of the earlier scraper and holds
  the archive's rebuild time. Remove it when the MCP transport is reworked.
- Tables are flattened to one line per row with ` | ` between cells. Spanning cells lose
  their alignment.
- `npm run lint` has no ESLint configuration to run against.
