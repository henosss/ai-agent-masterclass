# AI Agent Masterclass

A standard-library Python example of a tool-using agent. It screens fictional 800 m athletes with illustrative cutoffs and uses a separate policy to decide when simulated research spending is justified. Use synthetic data throughout. The cutoffs carry no claim about real athletic potential or eligibility.

## Run locally

Use Python 3.10 or later. Run the tests from the repository root.

```sh
python3 -m unittest discover -v
```

This example creates an ignored SQLite database, defers when the personal best is missing, then resumes the same task.

```python
from agent import Agent
from memory import CheckpointStore

agent = Agent(CheckpointStore("checkpoints.sqlite3"))
task = agent.run(
    "fictional-runner-001",
    "Apply the illustrative 800 m screening thresholds",
    {"athlete": {"age": 19}},
)
print(task.status)  # deferred
print(task.collected_information["input_issues"]["missing_fields"])  # ['pb_seconds']

task = agent.run("fictional-runner-001", information={
    "athlete": {"pb_seconds": 109.5},
})
print(task.status)  # completed
print(task.collected_information["last_tool_result"]["status"])
# meets_illustrative_thresholds
```

Use a fresh task ID or database to rerun this example from the beginning. Keep local databases and their sidecars out of version control.

## Modules

| Module | Responsibility |
| --- | --- |
| `tools.py` | Screen for age strictly below 20 and personal best strictly below 110 seconds. Age is a positive whole number. Personal best is a positive finite number. Omitted values and `None` are missing. Results report both missing and invalid fields, with invalid input taking precedence in the status. |
| `tool_registry.py` | Register tools with descriptions, field validators, permissions, declared side effects and fixed costs. Reject unknown tools, extra or invalid arguments, and missing permissions before calling a handler. |
| `memory.py` | Store the latest checkpoint per task ID, with a UTC timestamp on each write. Use `save` to upsert, `load` to read, and `update` to change selected checkpoint fields. Collected information uses JSON-compatible values. |
| `agent.py` | Pass the objective, checkpoint state, available tools and most recent result to a replaceable decision callable. Execute tools through the registry and persist results. Each call to `run` allows up to five decisions. |
| `decision_policy.py` | Score evidence quality, prioritize research, defer low-value work and escalate spending that requires review. |

A custom decision engine takes a context dictionary and returns an `Action` with kind `tool`, `complete` or `defer`. Pass it to `Agent(..., decision_engine=your_engine)`. For a tool call, supply the registered name and a dictionary of arguments. A billable simulated research call also needs a `ResearchRequest` with a stated purpose, evidence ratings and expected gain.

## Simulated research budget

Costs are nonnegative whole units. The default soft and hard limits are 5 and 10 units per task. The policy scores reliability, relevance and corroboration on a 0–100 scale with default weights of 2, 1 and 1. A score of 75 or higher marks evidence as sufficient. Research with an expected gain below 25 is deferred. Within the hard limit, a step crossing the soft limit can proceed automatically if evidence is still insufficient, its purpose is `verify_conflicting_evidence`, and its expected gain is at least 60. Configure the limits, weights, thresholds and allowed purposes through `DecisionPolicy`.

Decisions report the reason, proposed cost, projected total, approved cost, evidence score and whether approval is required. Athletic screening results have no input to the spending policy. An escalation records a review requirement. To continue, an operator needs to revise the proposal or deliberately configure a different policy. The agent has no approval service and cannot automatically authorize spending above the configured hard limit.

## Checkpoint behavior

A deferred task can resume with additional information. Supplied screening fields update the existing athlete record. A completed task returns its existing checkpoint. When the iteration cap is reached, the task is deferred and can be resumed in a later call.

The agent reserves the approved cost and records an `executing` checkpoint before invoking a tool. If the handler fails or the process stops mid-call, the outcome may be unknown. The reservation stays in place and the agent leaves the checkpoint for review. After reviewing the tool outcome and reconciling the recorded cost, an operator can use `CheckpointStore.update` to make the task eligible to resume. Side-effect metadata describes tool behavior. Permission checks use the labels passed to the agent, and registered Python handlers run locally with the process's privileges.

## Persistent race results

Use stable fictional athlete IDs and a unique race ID for each start, including
the meet, event and round. Reuse those IDs when importing or correcting a race.

```python
from athletes import AthleteStore
from tools import evaluate_athlete

store = AthleteStore("athletes.sqlite3")
race = ("fiction-1", "demo-800-heat", "800 m", "2025-03-01")
store.record_result(*race, 111, verified=True, source="fictional meet sheet")
store.record_result(*race, 109.5, verified=True, source="amended sheet",
                    correction_reason="timing review")
print(store.history(*race[:2]))
print(store.progression("fiction-1", "800m"))
print(evaluate_athlete(age=19, pb_seconds=store.personal_bests("fiction-1").get("800m")))
```

A matching current result returns False even if the source differs. A changed
result requires a correction reason, so replaying the original import after
a correction raises ValueError. Successful writes return True. Event keys
ignore case and whitespace. Use ISO dates and positive elapsed seconds.

## Offline discovery

Use `discovery.py` with manually supplied public competition text. Preview
structured leads with `extract_leads` before saving. Supply one competition per
call and one result per line. Put the date and venue above the results and
use an event heading or include the event on each line.

```python
from discovery import DiscoveryStore, extract_leads

bulletin = """በቆጂ 2025-03-19
800 ሜትር
ስም፡ ምሳሌ ሙከራ ዕድሜ 19 1:59.25
1500m
Name: Example Runner, age 18, 4:07.50
"""
metadata = dict(source_url="https://example.org/fictional-meet", source_type="ocr")
for lead in extract_leads(bulletin, **metadata):
    print(lead.event, lead.seconds, lead.review_reasons)

store = DiscoveryStore("discovery.sqlite3")
print(store.import_text(bulletin, **metadata))  # 2 on first import, 0 on replay
for lead in store.leads():
    print(lead.verification_status, lead.review_reasons)
```

- Use `source_type="announcement"` for schedules, `"results"` for race sheets
  or `"ocr"` for plain text already extracted from a scan. For a UTF-8 file,
  pass `Path("bulletin.txt").read_text(encoding="utf-8")` from `pathlib`.
  OCR leads always require review. The importer never fetches a URL.
- Supported places include Arsi (አርሲ), Bale (ባሌ), Bekoji (በቆጂ) and
  Addis Ababa (አዲስ አበባ). Prefer Gregorian YYYY-MM-DD or full English
  month names. Use Arabic digits and times like 1:58.35, 118.35 seconds
  or 1 ደቂቃ 58.35 ሰከንድ. Only explicit ages are read.
- Missing fields become Python `None` and SQL NULL. Check review reasons for
  ambiguous values, malformed times and unlabelled names. Read `store.leads()`
  after imports to see possible conflicts across reports for the same name,
  event and day (or source URL when undated). Different rounds can trigger
  this check. All rows remain UNVERIFIED, even with no review reasons.
- Only structured fields go into `discovery_leads`. Repeated normalized rows
  from the same source are ignored. Different sources or review flags can
  produce separate leads. There is no automatic link to verified records.
- Remove private details before import. Common contact patterns are filtered,
  URL queries and fragments are dropped, and raw input is discarded. Filters
  cannot guarantee redaction. Use public competition URLs only. Keep source
  files and local databases out of Git. Use fictional data for tests.

## Optional screening providers

Pass a callable from `llm_provider.py` to the agent. For example, with an existing store and an installed local model:

```python
from llm_provider import LocalProvider

agent = Agent(store, decision_engine=LocalProvider("llama3.2"))
```

- `SimulatedProvider()` reproduces the default offline behavior.
- `LocalProvider(model)` uses an OpenAI-compatible server with JSON mode at `http://127.0.0.1:11434/v1`. Override `base_url` if needed.
- `OpenAIProvider(model)` and `GeminiProvider(model)` use `OPENAI_API_KEY` and `GEMINI_API_KEY`, respectively. Choose a model supporting JSON mode.

Each network decision sends the objective, athlete and last tool result to the configured endpoint. Cloud calls may incur charges outside the simulated budget. Models can defer for review or confirm the default screening step. Connection failures, HTTP errors, timeouts and invalid responses defer screening without retrying. Each attempt uses a 30-second socket timeout and a 1 MiB response limit.

Leaving out `decision_engine` keeps screening offline even when API keys are set.
Discovery stays offline unless you supply an extractor. Use synthetic screening inputs,
keep credentials outside source control and use only trusted model endpoints.

### Request and spending limits

All chat providers accept the same limits. This example configures a provider
without calling it. The numbers illustrate the accounting rules only.

```python
from llm_provider import OpenAIProvider

provider = OpenAIProvider(
    "your-model", max_requests=3,
    budget_microusd=10_000, request_ceiling_microusd=5_000,
)
```

- Each `Agent.run` starts a fresh allowance, including on resume. The default
  is five requests. Zero blocks requests. Use one provider per concurrent run.
  For standalone extraction the allowance spans the batch. Call
  `provider.begin_run()` only at the start of a new batch.
- One million micro-USD equals $1. The example reserves $0.005 per attempt,
  allowing two attempts within $0.01. Failures consume the full reservation.
  A configured budget blocks calls when the ceiling is unknown. Omitting the
  budget leaves spending uncapped. The simulated tool budget is independent.
- Supply a guaranteed worst-case per-request ceiling covering the largest
  input, 512 output tokens and any other charges. The application enforces
  the reservation limit. It cannot verify pricing or cap the vendor invoice
  if that ceiling is too low. Leave the ceiling unset with a configured
  budget until you know the bound.
- Inspect `provider.usage` before the next run for requests, reserved micro-USD
  (None if unknown), reported prompt, completion and total tokens, and
  `missing_usage`, the count of attempts without a known token total.
  Counters are in memory. No response bodies or transport errors are logged.

### Optional English and Amharic extraction

```python
from discovery import extract_leads
from extraction import AnnouncementExtractor
from llm_provider import LocalProvider

extractor = AnnouncementExtractor(LocalProvider("llama3.2", max_requests=2))
rows = extract_leads("በ800 ሜትር፣ አሸናፊ፡ ምሳሌ ሯጭ፣ 1:55", extractor=extractor)
```

The Python parser runs first. For one short, single-line result with a gap,
the extractor can ask the model to confirm a literal Winner, Runner, አሸናፊ
or ሯጭ label or a distance such as `800-meter`. It skips conflicting rows,
multiline reports and detected contacts. The entire eligible line goes to the
endpoint. Remove private data first. Contact detection is incomplete.

Only exact candidate matches can fill missing name or event fields. All other
facts stay under parser control. Unresolved ambiguities need human review.
Model-assisted rows retain parser flags and gain `model_assisted`. Failed
requests leave parser results intact. Passing the same extractor option to
`DiscoveryStore.import_text` writes only UNVERIFIED leads. Reimports with
different evidence may create separate leads. Verified records are untouched.

## Import competition tables

Run `python3 competition.py /private/path/results.db /private/path/inbox` to process
every UTF-8 `*.results.txt` in a folder. You can also pass one or more files.
Use a private directory outside the repository. The database is local and unencrypted.
Use authorized exports only. The command does not download websites or call an LLM.

Each file starts with the public meet results URL, followed by its title, optional
venue heading, date and tables. Example with fictional rows:

```text
https://worldathletics.org/competition/calendar-results/results/7234052?eventId=10229501
# Fictional meet
### 24–29 MAR 2026
## Men's 800 Metres
Semifinal - Heat 1
Place | Name | Birth Date | | Mark
1. | Sample Runner | 2008 | ETH | 1:55.05
Final
Place | Name | Birth Date | | Mark
 | Sample Runner | 2008 | ETH | DNF
```

Use pipes or tabs, retaining blank columns. Repeat event headings for other groups.
Dates use English month abbreviations, single days or same-month ranges. Include
the heat identifier where applicable. Unsupported formats or conflicting rows
abort the import transaction. The identity key combines meet, category, distance,
round/heat, normalized name and country. Same-name athletes can collide. Review
conflicts against the source before reimporting. This is separate from verified PBs.

Query `competition_review` for start/end dates, age bounds at the meet, group
(under 20, 20 plus or uncertain), time_ms, status and review_status. Age bands
are for scouting only. A non-finish creates a review flag with no inferred cause.
Birth year and inferred age bounds are stored, not full birth dates. Every row
remains UNVERIFIED. Duplicate rows retain the first source URL. URL filters
retain eventId and gender only for recognized World Athletics results links.

## Pipeline A — official event discovery

The first connector monitors the [Addis Ababa Grand Prix organizer index](https://eafresult.com.et/results)
for men's and women's 800 m and 1500 m events. It reports scheduled events only.
A start list, a pending page or a final heading does not establish a performance.
World Athletics result scraping is disabled. See its [data use notice](https://www.worldathletics.org/en/stats/records?type=2).
Use the separate competition importer for authorized tables.

After merge, select **Actions → Official event discovery → Run workflow → main**.
Read the run summary. No API key, model or paid service is required by the script.
To opt in to Mondays at 06:17 UTC set the repository Actions variable
`ENABLE_OFFICIAL_DISCOVERY` to `true`. Remove it to stop weekly network checks.
Hosted runs produce independent summaries, not a persistent athlete database.

Local examples with an optional persistent event index:

```sh
python3 official_events.py --snapshot /private/path/meet.html --database /private/path/index.db
python3 official_events.py --live --database /private/path/index.db
```

The live command checks robots.txt, refuses redirects, then reads the one public
index. It needs an English meet title, a unique English date and visible event
headings in the HTML. JavaScript-only pages and ambiguous dates require review.
A missing group is not proof that no such race occurred. Last seven days includes
today and the six previous UTC dates. The source is a single meet series, not
a comprehensive federation calendar. No athlete names, marks or health inferences
are written to official_event_leads. Repeat snapshots skip previously seen event
keys. No missing or cancelled events are deleted automatically.
