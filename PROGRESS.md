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
