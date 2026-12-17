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
