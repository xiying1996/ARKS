"""Unified search schema for ARKS v3."""

from dataclasses import dataclass, field
from typing import List

from arks.domain.query import QueryLevel


@dataclass
class SearchPath:
    """A single search path configuration."""

    level: QueryLevel
    query: str
    budget: float
    status: str = "pending"  # pending, running, completed, failed


@dataclass
class SearchResult:
    """Result from a single search path execution."""

    level: QueryLevel
    query: str
    answer: str
    quality_score: float
    latency_ms: float
    cost: float
    issues: List[str] = field(default_factory=list)
    contexts: List[str] = field(default_factory=list)
    source_ids: List[str] = field(default_factory=list)
    source_files: List[str] = field(default_factory=list)


@dataclass
class CompetitionResult:
    """Result from answer competition."""

    selected_answer: str
    selected_level: QueryLevel
    selected_query: str
    selected_score: float
    runner_up: str = ""
    reason: str = ""
    selection_mode: str = "highest_score"
    score_gap: float = 0.0
    llm_used: bool = False
    fallback_used: bool = False


@dataclass
class QueryResponse:
    """Final response from the system."""

    answer: str
    quality_score: float
    level: QueryLevel
    issues: list
    steps: list
    terminated_reason: str
    from_cache: bool = False
