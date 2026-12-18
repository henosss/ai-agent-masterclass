# Progress

- Implemented strict, illustrative 800 m screening for fictional athletes, with separate missing and invalid fields.
- Implemented a tool registry with pre-execution validation, permission checks, side-effect descriptions and simulated costs.
- Implemented SQLite checkpoints with upserts, partial updates, UTC timestamps and stale-write checks for the agent.
- Implemented the replaceable simulated decision loop, deferral and resumption, a five-iteration cap per run, and spending reservations before tool calls.
- Implemented evidence scoring and budget decisions with configurable soft-limit exceptions and hard-limit enforcement.
- Added standard-library tests across all five modules, including threshold and budget boundaries, invalid inputs, permission rejection, persistence, recovery and iteration limits.

The included engine and research evidence are simulated. Cost units and policy thresholds are illustrative defaults. The default registry has one local screening tool. Research extensions, approval handling and interrupted-tool reconciliation require an operator or application integration.

Validation on Python 3.12.14 passed all 29 tests with `python3 -m unittest discover -v`.

## Persistent athlete database

- Added a standard-library SQLite AthleteStore keyed by athlete and race IDs.
  It stores verified results across events, including slower races and ties.
  Repeated imports of the current mark create no additional records.
- Corrections append a dated revision with source and reason. History retains
  prior marks. Personal bests and chronological progression use current marks.
  Progression includes a running best and seconds gained over the preceding
  race (positive for faster, negative for slower, None for the first race).
- Added an opt-in example in README.md for screening with a stored 800 m best.
  The existing screening and checkpoint interfaces are unchanged.

Python 3.12.14 passed all 34 tests with `python3 -m unittest discover -v`.
All 29 original tests passed before and after the change. Five new tests cover
duplicates and distinct starts, multiple events and athletes, corrected results
and progression, persistence across Python processes, and invalid or unverified
input. All fixtures are fictional.

### Remaining limitations

Callers verify sources and supply consistent IDs. Different IDs for the same
start can produce duplicates. The store supports timed races only and sorts
same-day races by race ID, so use sortable IDs when round order matters.
Screening remains specific to 800 m. The database is local and unencrypted.
Use fictional data only and keep database files out of version control.

## Offline athlete discovery

Implemented a standard-library importer for manually supplied English and
Amharic announcements, result sheets and previously extracted OCR text.
It recognizes 800 m and 1500 m marks, converts times to seconds and extracts
explicit names, reported ages, dates and locations in Arsi, Bale, Bekoji
and Addis Ababa. Source categories and public URLs are supplied separately.

DiscoveryStore stores structured UNVERIFIED rows in discovery_leads with
a unique fingerprint for replay protection. Missing values are NULL.
Review reasons identify uncertain fields and possible conflicting reports.
The importer discards raw text and never writes to verified race tables.
The default parser uses no network access, athlete outreach, age inference, OCR engine or LLM.

Validation with `python3 -m unittest discover` passed 34 tests on the original
main checkout and 45 tests after implementation. The 11 new tests cover
bilingual text, multiple results, announcements, OCR, missing and conflicting
fields, time validation, contact filtering, duplicate imports, fresh-process
persistence and isolation from verified results in a shared database.

Limitations include rule-based parsing of short rows, inherited headings,
limited spellings and no Ethiopian calendar conversion. Free prose, clock
times, ambiguous names and OCR errors need human review. Matching uses
reported fields, so distinct anonymous results may collapse and conflicting
reports may represent different races. Local SQLite files are unencrypted.
No verification or promotion workflow is included.

## Optional LLM screening providers

The agent still uses simulated decisions by default. OpenAI, Gemini and
local chat models can confirm a screening step or defer to a reviewer.
The application selects the tool and arguments. Offline discovery is unchanged.
Provider tests use mocked responses and cover unexpected actions and redirects.
Live provider compatibility remains unverified.

## PR 4 review updates

- Network failures defer screening without retries. Responses are size limited.
- Per-run request limits and optional spending reservations cover screening
  and extraction. Token counts are recorded when available. Operators supply
  the per-request cost bound. Actual vendor billing remains unverified.
- Added optional English and Amharic evidence selection after local parsing.
  It can fill missing names or distances on single results. Ambiguous reports
  remain subject to review. Simulation and offline parsing remain the defaults.
- All 53 previous tests and 12 new tests passed with mocked model transport.

## Competition imports

- Added local batch processing for men's and women's 800 m and 1500 m result tables,
  including separate rounds, non-finishes and uncertain ages. No live scraper or scheduler.
- Six new tests and 68 previous tests passed. A temporary integration check on five
  partial results tables from the Ethiopian Championships (7234052) and Addis Ababa
  Grand Prix (7239468) imported 74 times and one DNF. Repeating added zero rows.
  No real athlete data or database is included in this branch.
- Remaining limits include same-name ambiguity, source format variation and the
  need for authorized exports. Age rankings and promotion to verified data are pending.

## Pipeline A — organizer index

First metadata connector for the Addis Ababa Grand Prix. Added manual and opt-in
weekly reports, with optional local SQLite storage. 82 tests passed locally
including mocked network checks. Retrieved rendered page text matched all four
target groups. Direct HTTP from GitHub Actions remains unverified. No athlete
marks were acquired by this connector. Broader meet coverage, authorized timing
feeds and persistent hosted storage remain open.
