"""A bounded agent loop for local, simulated workflows."""

from copy import deepcopy
from dataclasses import asdict, dataclass, field

from decision_policy import DecisionPolicy, ResearchRequest
from memory import Checkpoint
from tool_registry import InvalidArguments, default_registry
from tools import valid_age, valid_pb


MAX_ITERATIONS = 5


@dataclass(frozen=True)
class Action:
    kind: str
    tool_name: str | None = None
    arguments: dict = field(default_factory=dict)
    reason: str | None = None
    research: ResearchRequest | None = None


def simulated_decision(context):
    """Choose the default screening tool and complete after it returns a result."""
    if context["last_tool_result"] is not None:
        return Action("complete")
    athlete = context["collected_information"].get("athlete", {})
    return Action("tool", "evaluate_athlete", {
        key: athlete[key] for key in ("age", "pb_seconds") if key in athlete
    })


class _SpendingBlocked(Exception):
    def __init__(self, decision):
        self.decision = decision


class Agent:
    def __init__(self, store, registry=None, decision_engine=simulated_decision,
                 policy=None, permissions=()):
        self.store = store
        self.registry = registry if registry is not None else default_registry()
        self.decision_engine = decision_engine
        self.policy = policy if policy is not None else DecisionPolicy()
        self.permissions = frozenset(permissions)

    def _finish(self, checkpoint, status, next_action):
        checkpoint.status = status
        checkpoint.next_action = next_action
        return self.store.save_if_current(checkpoint)

    def run(self, task_id, objective=None, information=None):
        """Start or resume a task, merging new screening fields with stored values."""
        if information is not None and not isinstance(information, dict):
            raise ValueError("Information must be a dictionary.")
        checkpoint = self.store.load(task_id)
        if checkpoint is None:
            if not isinstance(objective, str) or not objective.strip():
                raise ValueError("A new task requires a nonempty objective.")
            checkpoint = Checkpoint(task_id, objective)
        elif objective is not None and objective != checkpoint.objective:
            raise ValueError("An existing task already has an objective.")
        elif checkpoint.status in {"completed", "executing"}:
            return checkpoint

        if information is not None:
            updates = dict(information)
            if "athlete" in updates:
                athlete = updates["athlete"]
                if not isinstance(athlete, dict):
                    raise ValueError("Athlete information must be a dictionary.")
                stored_athlete = checkpoint.collected_information.get("athlete", {}).copy()
                # Persist validation failures without serializing arbitrary values.
                for key, validate in (("age", valid_age), ("pb_seconds", valid_pb)):
                    if key in athlete:
                        value = athlete[key]
                        stored_athlete[key] = value if value is None or validate(value) else "invalid"
                updates["athlete"] = stored_athlete
            checkpoint.collected_information.update(updates)
            if updates:
                checkpoint.collected_information.pop("last_tool_result", None)

        checkpoint = self._finish(checkpoint, "pending", "Choose next action.")
        last_tool_result = None
        if not checkpoint.collected_information.get("input_issues"):
            last_tool_result = checkpoint.collected_information.get("last_tool_result")
        begin_run = getattr(self.decision_engine, "begin_run", None)
        if callable(begin_run):
            begin_run()
        for iteration in range(1, MAX_ITERATIONS + 1):
            context = {
                **asdict(checkpoint),
                "iteration": iteration,
                "available_tools": self.registry.describe(),
                "last_tool_result": deepcopy(last_tool_result),
            }
            action = self.decision_engine(context)
            if not isinstance(action, Action):
                raise ValueError("Decision engine must return an Action.")
            if action.kind == "complete":
                return self._finish(checkpoint, "completed", None)
            if action.kind == "defer":
                return self._finish(checkpoint, "deferred", action.reason or "Review task.")
            if action.kind != "tool" or not isinstance(action.tool_name, str):
                raise ValueError("Expected complete, defer, or a named tool action.")

            def reserve(tool):
                nonlocal checkpoint
                decision = self.policy.decide(checkpoint.budget_spent, tool.cost, action.research)
                checkpoint.collected_information["budget_decision"] = asdict(decision)
                if decision.action in {"defer", "escalate"}:
                    raise _SpendingBlocked(decision)
                checkpoint.budget_spent += decision.approved_cost
                checkpoint = self._finish(
                    checkpoint, "executing", f"Review outcome of {tool.name} before retrying."
                )

            try:
                last_tool_result = self.registry.execute(
                    action.tool_name, action.arguments, self.permissions, before_execute=reserve
                )
            except _SpendingBlocked as exc:
                status = "escalated" if exc.decision.requires_approval else "deferred"
                return self._finish(checkpoint, status, exc.decision.reason)
            except InvalidArguments as exc:
                if checkpoint.status == "executing":
                    raise
                checkpoint.collected_information["input_issues"] = {
                    "missing_fields": exc.missing_fields,
                    "invalid_fields": exc.invalid_fields,
                }
                return self._finish(checkpoint, "deferred", "Provide or correct the reported fields.")
            except (KeyError, PermissionError) as exc:
                if checkpoint.status == "executing":
                    raise
                return self._finish(checkpoint, "deferred", str(exc))

            checkpoint.collected_information.pop("input_issues", None)
            checkpoint.collected_information["last_tool_result"] = last_tool_result
            if isinstance(last_tool_result, dict) and (
                last_tool_result.get("missing_fields") or last_tool_result.get("invalid_fields")
            ):
                checkpoint.collected_information["input_issues"] = {
                    "missing_fields": last_tool_result.get("missing_fields", []),
                    "invalid_fields": last_tool_result.get("invalid_fields", []),
                }
                return self._finish(checkpoint, "deferred", "Provide or correct the reported fields.")
            checkpoint = self._finish(checkpoint, "pending", "Review the tool result.")

        return self._finish(checkpoint, "deferred", "Five iterations reached. Review before resuming.")
