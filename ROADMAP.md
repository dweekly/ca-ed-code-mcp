# Roadmap

Stack-ranked. The top item is what to do next.

## Next

- **Add the two deploy secrets and confirm the weekly job stays enabled.** The refresh job
  needs `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`. It commits a publish record on
  every run, which is expected to count as the repository activity GitHub requires every 60
  days ([GitHub docs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows)).
  GitHub does not define "activity", so this is unproven until the job is still running
  after a quiet 60 days.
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
  history note. Any statement that is neither a plain date nor one of the routine lines
  listed in `corpus/build.py` sets `read_history`, so a new wording is flagged, not missed.
  The list of routine lines was built from the Education Code's notes in the December 2026
  archive. Other codes use more wordings ("Enacted 1872." alone appears 1,000 times) and
  would be over-flagged until the list grows.
- `read_text` is a search for a section speaking about its own operation or repeal. Three
  review rounds in a row each found wordings it missed (the last: "implement this section
  only in fiscal years in which sufficient funds have been appropriated"), and it also marks
  some sections it should not. A list of patterns over free text will keep missing some;
  treat it as a prompt to read, not as coverage. It does not flag the other sections of an
  article or chapter that one section sunsets, and it does not flag dates that apply to one
  subdivision. Carrying a sunset down from the section that
  states it to the sections it covers would need the table of contents.
- The archive keeps sections that are repealed by their own terms (17070.53). Nothing
  compares a section's stated end date with today's date.
- `fetchedAt` in the MCP tool's result is kept for callers of the earlier scraper and holds
  the archive's rebuild time. Remove it when the MCP transport is reworked.
- Tables are flattened to one line per row with ` | ` between cells. Spanning cells lose
  their alignment.
- `npm run lint` has no ESLint configuration to run against.
