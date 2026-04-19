"""Execution context for tracking execution traces."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


# Re-export QueryLevel from domain for backward compatibility
# Deprecated: import from arks.domain.query instead
from arks.domain.query import QueryLevel

QueryLevel = QueryLevel


@dataclass
class Step:
    """
    A single step in the execution trace.

    Attributes:
        type: Step type (ROUTE, RETRIEVE, EVAL, etc.)
        input: Input data for this step
        output: Output data from this step
        level: Query level if applicable
        latency_ms: Time taken for this step
    """

    type: str
    input: Dict[str, Any]
    output: Dict[str, Any]
    level: Optional[QueryLevel] = None
    latency_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type,
            "input": self.input,
            "output": self.output,
            "level": self.level.value if self.level else None,
            "latency_ms": self.latency_ms,
        }


@dataclass
class ExecutionContext:
    """
    Context for tracking the full execution of a query.

    Contains:
        - query: Original user query
        - trace_id: Unique identifier for tracing this query across shards
        - steps: Execution trace for debugging/replay
        - candidate_strategies: Strategies being considered
        - issues: Structured issues from evaluations
        - answers: Multiple candidate answers
        - current_level: Current execution level
    """

    query: str
    trace_id: str = ""
    steps: List[Step] = field(default_factory=list)
    candidate_strategies: List[QueryLevel] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)
    answers: List[str] = field(default_factory=list)
    current_level: QueryLevel = QueryLevel.L1

    def add_step(self, step: Step) -> None:
        """Add a step to the execution trace."""
        self.steps.append(step)

    def add_issues(self, issues: List[str]) -> None:
        """Add issues from evaluation."""
        self.issues.extend(issues)

    def add_answer(self, answer: str) -> None:
        """Add a candidate answer."""
        self.answers.append(answer)

    def get_trace(self) -> List[Dict[str, Any]]:
        """Get execution trace as list of dicts."""
        return [step.to_dict() for step in self.steps]


@dataclass
class QueryRecord:
    """A record of a past query for history."""

    query: str
    answer: str
    quality_score: float
    level: QueryLevel
    timestamp: datetime

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "answer": self.answer,
            "quality_score": self.quality_score,
            "level": self.level.value,
            "timestamp": self.timestamp.isoformat(),
        }
