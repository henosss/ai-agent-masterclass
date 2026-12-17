"""Decide whether a synthetic research step warrants simulated spending."""

from dataclasses import dataclass


def _nonnegative_integer(value, label):
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer.")


def _score(value, label):
    _nonnegative_integer(value, label)
    if value > 100:
        raise ValueError(f"{label} must be between 0 and 100.")


@dataclass(frozen=True)
class Evidence:
    reliability: int
    relevance: int
    corroboration: int

    def __post_init__(self):
        for name in ("reliability", "relevance", "corroboration"):
            _score(getattr(self, name), name)


@dataclass(frozen=True)
class ResearchRequest:
    purpose: str
    evidence: Evidence | None = None
    expected_gain: int = 0

    def __post_init__(self):
        if not isinstance(self.purpose, str) or not self.purpose.strip():
            raise ValueError("Purpose must be a nonempty string.")
        if self.evidence is not None and not isinstance(self.evidence, Evidence):
            raise ValueError("Evidence must be an Evidence object.")
        _score(self.expected_gain, "Expected gain")


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    proposed_cost: int
    projected_total: int
    approved_cost: int
    requires_approval: bool
    evidence_score: float | None = None


@dataclass(frozen=True)
class DecisionPolicy:
    soft_limit: int = 5
    hard_limit: int = 10
    evidence_weights: tuple[int, int, int] = (2, 1, 1)
    sufficient_evidence: int = 75
    minimum_gain: int = 25
    exceptional_gain: int = 60
    exceptional_purposes: frozenset[str] = frozenset({"verify_conflicting_evidence"})

    def __post_init__(self):
        _nonnegative_integer(self.soft_limit, "Soft limit")
        _nonnegative_integer(self.hard_limit, "Hard limit")
        if self.soft_limit > self.hard_limit:
            raise ValueError("Soft limit cannot exceed hard limit.")
        weights = tuple(self.evidence_weights)
        if len(weights) != 3:
            raise ValueError("Supply three evidence weights.")
        for weight in weights:
            _nonnegative_integer(weight, "Evidence weight")
        if not any(weights):
            raise ValueError("At least one evidence weight must be positive.")
        object.__setattr__(self, "evidence_weights", weights)
        _score(self.sufficient_evidence, "Sufficient evidence")
        _score(self.minimum_gain, "Minimum gain")
        _score(self.exceptional_gain, "Exceptional gain")
        if self.exceptional_gain < self.minimum_gain:
            raise ValueError("Exceptional gain cannot be below minimum gain.")
        if isinstance(self.exceptional_purposes, str):
            raise ValueError("Exceptional purposes must be a collection of names.")
        purposes = frozenset(self.exceptional_purposes)
        if any(not isinstance(purpose, str) or not purpose.strip() for purpose in purposes):
            raise ValueError("Exceptional purposes must be nonempty strings.")
        object.__setattr__(self, "exceptional_purposes", purposes)

    def score_evidence(self, evidence):
        if not isinstance(evidence, Evidence):
            raise ValueError("Evidence must be an Evidence object.")
        values = (evidence.reliability, evidence.relevance, evidence.corroboration)
        weighted_total = sum(weight * value for weight, value in zip(
            self.evidence_weights, values
        ))
        return weighted_total / sum(self.evidence_weights)

    def decide(self, budget_spent, cost, request=None):
        """Prioritize expected evidence gains without using athletic results."""
        _nonnegative_integer(budget_spent, "Budget spent")
        _nonnegative_integer(cost, "Proposed cost")
        if request is not None and not isinstance(request, ResearchRequest):
            raise ValueError("Request must be a ResearchRequest object.")
        quality = None
        if request is not None and request.evidence is not None:
            quality = self.score_evidence(request.evidence)
        total = budget_spent + cost

        if cost == 0 and request is None:
            return Decision("proceed", "Tool is free.", cost, total, 0, False)
        if total > self.hard_limit:
            return Decision("escalate", "Projected spending exceeds the hard limit.",
                            cost, total, 0, True, quality)
        if quality is None:
            return Decision("defer", "Provide a research purpose and evidence assessment.",
                            cost, total, 0, False, quality)
        if quality >= self.sufficient_evidence:
            return Decision("defer", "Existing evidence is sufficient.",
                            cost, total, 0, False, quality)
        if request.expected_gain < self.minimum_gain:
            return Decision("defer", "Expected evidence gain is below the minimum.",
                            cost, total, 0, False, quality)
        if total <= self.soft_limit:
            return Decision("prioritize", "Evidence gap warrants research within the soft limit.",
                            cost, total, cost, False, quality)
        if (request.purpose in self.exceptional_purposes
                and request.expected_gain >= self.exceptional_gain):
            return Decision("prioritize", "Research meets the predefined soft-limit exception.",
                            cost, total, cost, False, quality)
        return Decision("escalate", "Projected spending exceeds the soft limit without an exception.",
                        cost, total, 0, True, quality)
