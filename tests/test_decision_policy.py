import unittest

from decision_policy import DecisionPolicy, Evidence, ResearchRequest


class DecisionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = DecisionPolicy()
        self.gap = Evidence(40, 80, 20)
        self.routine = ResearchRequest("routine", self.gap, 60)
        self.exception = ResearchRequest("verify_conflicting_evidence", self.gap, 60)

    def test_scoring_is_weighted_and_configurable(self):
        self.assertEqual(self.policy.score_evidence(self.gap), 45)
        self.assertEqual(DecisionPolicy(evidence_weights=(0, 1, 0)).score_evidence(self.gap), 80)
        for value in (0, 100):
            self.assertEqual(self.policy.score_evidence(Evidence(value, value, value)), value)

    def test_soft_limit_and_structured_costs(self):
        decision = self.policy.decide(3, 2, self.routine)
        self.assertEqual(decision.action, "prioritize")
        self.assertEqual((decision.proposed_cost, decision.projected_total, decision.approved_cost),
                         (2, 5, 2))
        self.assertFalse(decision.requires_approval)
        self.assertTrue(decision.reason)
        self.assertEqual(decision.evidence_score, 45)

    def test_soft_exception_requires_both_purpose_and_gain(self):
        low_gain = ResearchRequest(self.exception.purpose, self.gap, 59)
        for request in (self.routine, low_gain):
            with self.subTest(request=request):
                decision = self.policy.decide(5, 1, request)
                self.assertEqual(decision.action, "escalate")
                self.assertTrue(decision.requires_approval)
                self.assertEqual(decision.approved_cost, 0)
        self.assertEqual(self.policy.decide(5, 1, self.exception).approved_cost, 1)
        custom = DecisionPolicy(exceptional_purposes={"routine"})
        self.assertEqual(custom.decide(5, 1, self.routine).approved_cost, 1)

    def test_hard_limit_blocks_even_exception(self):
        self.assertEqual(self.policy.decide(9, 1, self.exception).approved_cost, 1)
        blocked = self.policy.decide(9, 2, self.exception)
        self.assertEqual(blocked.action, "escalate")
        self.assertEqual(blocked.approved_cost, 0)
        self.assertTrue(blocked.requires_approval)
        self.assertEqual(blocked.projected_total, 11)

    def test_defers_missing_evidence_sufficient_evidence_and_low_gain(self):
        for request in (
            None, ResearchRequest("routine"),
            ResearchRequest("routine", Evidence(75, 75, 75), 100),
            ResearchRequest("routine", self.gap, 24),
        ):
            with self.subTest(request=request):
                decision = self.policy.decide(0, 1, request)
                self.assertEqual(decision.action, "defer")
                self.assertFalse(decision.requires_approval)
                self.assertEqual(decision.approved_cost, 0)
        self.assertEqual(self.policy.decide(0, 1, ResearchRequest("routine", self.gap, 25)).action,
                         "prioritize")
        self.assertEqual(self.policy.decide(10, 0).action, "proceed")

    def test_rejects_invalid_configuration_and_inputs(self):
        for values in (
            {"soft_limit": 11}, {"soft_limit": -1}, {"hard_limit": True},
            {"evidence_weights": (0, 0, 0)}, {"evidence_weights": (1, 1)},
            {"evidence_weights": (1, -1, 1)}, {"sufficient_evidence": 101},
            {"exceptional_gain": 24}, {"exceptional_purposes": "routine"},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                DecisionPolicy(**values)
        for value in (True, -1, 101, 2.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Evidence(value, 50, 50)
        with self.assertRaises(ValueError):
            ResearchRequest("")
        with self.assertRaises(ValueError):
            ResearchRequest("routine", evidence="unrated")
        for spent, cost in ((-1, 1), (0, True), (0, 0.1)):
            with self.subTest(spent=spent, cost=cost), self.assertRaises(ValueError):
                self.policy.decide(spent, cost)
