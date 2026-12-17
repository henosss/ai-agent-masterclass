from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from agent import Action, Agent
from decision_policy import DecisionPolicy, Evidence, ResearchRequest
from memory import CheckpointStore
from tool_registry import Field, Tool, ToolRegistry


class AgentTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "checkpoints.sqlite3"
        self.store = CheckpointStore(self.path)
        self.agent = Agent(self.store)

    def test_screening_defers_and_resumes_with_partial_information(self):
        deferred = self.agent.run("runner", "Screen fictional runner", {"athlete": {"age": 19}})
        self.assertEqual(deferred.status, "deferred")
        self.assertEqual(deferred.collected_information["input_issues"]["missing_fields"],
                         ["pb_seconds"])
        self.assertNotIn("pb_seconds", deferred.collected_information["athlete"])
        restarted = Agent(CheckpointStore(self.path))
        completed = restarted.run("runner", information={"athlete": {"pb_seconds": 109}})
        result = completed.collected_information["last_tool_result"]
        self.assertEqual(result["status"], "meets_illustrative_thresholds")
        self.assertEqual(completed.status, "completed")
        self.assertNotIn("input_issues", completed.collected_information)
        self.assertEqual(completed.budget_spent, 0)
        self.assertEqual(restarted.run("runner"), completed)

    def test_invalid_fictional_input_defers_and_can_be_corrected(self):
        result = self.agent.run("runner", "Screen", {
            "athlete": {"age": True, "pb_seconds": float("nan")},
        })
        self.assertEqual(result.status, "deferred")
        self.assertEqual(result.collected_information["input_issues"]["invalid_fields"],
                         ["age", "pb_seconds"])
        corrected = self.agent.run("runner", information={
            "athlete": {"age": 20, "pb_seconds": 109},
        })
        self.assertEqual(corrected.collected_information["last_tool_result"]["status"],
                         "does_not_meet_illustrative_thresholds")

    def test_custom_engine_context_and_five_iteration_limit(self):
        registry = ToolRegistry()
        handler = Mock(return_value={"result": "synthetic"})
        registry.register(Tool("repeat", "Repeat the local check", handler, {}))
        engine = Mock(return_value=Action("tool", "repeat"))
        state = Agent(self.store, registry, engine).run("loop", "Check five times")
        self.assertEqual(state.status, "deferred")
        self.assertEqual(handler.call_count, 5)
        contexts = [call.args[0] for call in engine.call_args_list]
        self.assertEqual([context["iteration"] for context in contexts], [1, 2, 3, 4, 5])
        self.assertEqual(contexts[0]["available_tools"][0]["name"], "repeat")
        self.assertEqual(contexts[0]["objective"], "Check five times")
        self.assertEqual(contexts[1]["last_tool_result"], {"result": "synthetic"})
        self.assertEqual(self.store.load("loop"), state)

    def test_tool_cost_comes_from_registry_and_hard_limit_prevents_execution(self):
        registry = ToolRegistry()
        request = ResearchRequest("verify_conflicting_evidence", Evidence(20, 20, 20), 90)

        def gather():
            reserved = self.store.load("research")
            self.assertEqual((reserved.status, reserved.budget_spent), ("executing", 2))
            return {"evidence": "synthetic observation"}

        handler = Mock(side_effect=gather)
        registry.register(Tool("gather", "Gather local evidence", handler, {}, cost=2))
        agent = Agent(self.store, registry, lambda _: Action("tool", "gather", research=request),
                      DecisionPolicy(soft_limit=1, hard_limit=3))
        state = agent.run("research", "Check evidence")
        self.assertEqual((state.status, state.budget_spent), ("escalated", 2))
        decision = state.collected_information["budget_decision"]
        self.assertEqual((decision["approved_cost"], decision["projected_total"]), (0, 4))
        self.assertTrue(decision["requires_approval"])
        handler.assert_called_once_with()

    def test_permission_and_argument_checks_precede_budget_reservation(self):
        registry = ToolRegistry()
        handler = Mock()
        registry.register(Tool("gather", "Gather", handler, {
            "count": Field("Count", lambda value: type(value) is int),
        }, permissions=frozenset({"research"}), cost=2))
        cases = (("unknown", (), "Unregistered"), ("gather", (), "permissions"),
                 ("gather", ("research",), "reported fields"))
        for index, (name, permissions, reason) in enumerate(cases):
            with self.subTest(name=name, permissions=permissions):
                agent = Agent(self.store, registry, lambda _: Action("tool", name),
                              permissions=permissions)
                state = agent.run(str(index), "Check tools")
                self.assertEqual((state.status, state.budget_spent), ("deferred", 0))
                self.assertIn(reason, state.next_action)
        handler.assert_not_called()

    def test_failed_handler_leaves_recoverable_reservation_without_automatic_retry(self):
        registry = ToolRegistry()
        handler = Mock(side_effect=RuntimeError("simulated interruption"))
        registry.register(Tool("gather", "Gather", handler, {}, cost=1))
        request = ResearchRequest("routine", Evidence(0, 0, 0), 50)
        agent = Agent(self.store, registry, lambda _: Action("tool", "gather", research=request))
        with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
            agent.run("interrupted", "Check evidence")
        state = agent.run("interrupted")
        self.assertEqual((state.status, state.budget_spent), ("executing", 1))
        self.assertIn("Review outcome", state.next_action)
        handler.assert_called_once()

    def test_rejects_invalid_task_inputs_and_decisions(self):
        with self.assertRaises(ValueError):
            self.agent.run("new")
        with self.assertRaises(ValueError):
            self.agent.run("new", "Screen", [])
        with self.assertRaises(ValueError):
            self.agent.run("new", "Screen", {"athlete": []})
        bad_agent = Agent(self.store, decision_engine=lambda _: {"kind": "unknown"})
        with self.assertRaises(ValueError):
            bad_agent.run("new", "Screen")
        with self.assertRaises(ValueError):
            self.agent.run("new", "Different objective")

    def test_paid_tool_defers_without_research_assessment(self):
        registry = ToolRegistry()
        handler = Mock()
        registry.register(Tool("gather", "Gather", handler, {}, cost=1))
        state = Agent(self.store, registry, lambda _: Action("tool", "gather")).run(
            "research", "Check evidence"
        )
        self.assertEqual((state.status, state.budget_spent), ("deferred", 0))
        self.assertFalse(state.collected_information["budget_decision"]["requires_approval"])
        handler.assert_not_called()

    def test_running_tool_cannot_be_executed_again_by_another_runner(self):
        registry = ToolRegistry()

        def handler():
            other = Agent(CheckpointStore(self.path), registry, engine)
            self.assertEqual(other.run("shared").status, "executing")
            return {"result": "checked"}

        registry.register(Tool("check", "Check", handler, {}))

        def engine(context):
            if context["last_tool_result"] is not None:
                return Action("complete")
            return Action("tool", "check")

        state = Agent(self.store, registry, engine).run("shared", "Check once")
        self.assertEqual(state.status, "completed")

    def test_tool_reported_input_issues_defer_before_engine_can_complete(self):
        registry = ToolRegistry()
        handler = Mock(return_value={"missing_fields": ["source"], "invalid_fields": []})
        registry.register(Tool("check", "Check", handler, {}))
        agent = Agent(self.store, registry, lambda _: Action("tool", "check"))
        for _ in range(2):
            state = agent.run("source", "Check source")
            self.assertEqual(state.status, "deferred")
            self.assertEqual(state.collected_information["input_issues"]["missing_fields"],
                             ["source"])
        self.assertEqual(handler.call_count, 2)
