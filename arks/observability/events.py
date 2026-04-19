"""Typed observability events for ARKS execution telemetry."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, cast


def _utc_timestamp() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _serialize(value: Any) -> Any:
    """Serialize nested dataclass and enum values into JSON-safe objects."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): _serialize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    return value


class EventMixin:
    """Serialize event dataclasses into dictionaries."""

    def to_dict(self) -> Dict[str, Any]:
        # Using asdict with dict_factory to avoid mypy issue with EventMixin
        return cast(Dict[str, Any], _serialize(asdict(self)))  # type: ignore[call-overload]


@dataclass
class QueryCompletedEvent(EventMixin):
    """Final query-level execution metrics."""

    trace_id: str
    query: str
    final_query: str
    cache_hit: bool
    total_attempts: int
    rewrite_count: int
    upgrade_count: int
    retry_count: int
    final_level: str
    terminated_reason: str
    quality_score: float
    total_latency_ms: float
    estimated_cost: float
    llm_cost: float
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    first_round_hit: bool
    no_results: bool
    event_type: str = field(default="query_completed", init=False)
    timestamp: str = field(default_factory=_utc_timestamp)


@dataclass
class RoundCompletedEvent(EventMixin):
    """Per-round execution telemetry."""

    trace_id: str
    attempt: int
    query: str
    level: str
    strategies: List[str]
    decomposed_queries: int
    expanded_queries: int
    results: int
    valid_results: int
    selected_score: float
    round_cost: float
    round_latency_ms: float
    decision: str
    reason: str
    remaining_budget: float
    event_type: str = field(default="round_completed", init=False)
    timestamp: str = field(default_factory=_utc_timestamp)


@dataclass
class RetrievalEvent(EventMixin):
    """Per-query retrieval execution telemetry."""

    trace_id: str
    query: str
    top_k: int
    cache_hit: bool
    bm25_results: int
    embedding_results: int
    fused_candidates: int
    returned_results: int
    reranked: bool
    latency_ms: float
    empty_results: bool
    event_type: str = field(default="retrieval", init=False)
    timestamp: str = field(default_factory=_utc_timestamp)


@dataclass
class SearchPathEvent(EventMixin):
    """Per-path execution telemetry inside the parallel search engine."""

    trace_id: str
    query: str
    level: str
    status: str
    reserved_budget: float
    actual_cost: float
    quality_score: float
    latency_ms: float
    retrieved_count: int
    issues: List[str]
    event_type: str = field(default="search_path", init=False)
    timestamp: str = field(default_factory=_utc_timestamp)


@dataclass
class SelectorEvent(EventMixin):
    """Answer selection telemetry for candidate competition."""

    trace_id: str
    candidate_count: int
    valid_candidate_count: int
    selected_level: str
    selected_query: str
    selected_score: float
    selection_mode: str
    score_gap: float
    llm_used: bool
    fallback_used: bool
    reason: str
    selected_evidence_score: float = 0.0
    selected_source_count: int = 0
    selected_context_count: int = 0
    event_type: str = field(default="selector", init=False)
    timestamp: str = field(default_factory=_utc_timestamp)


@dataclass
class GenerationEvent(EventMixin):
    """Per-model invocation telemetry."""

    trace_id: str
    component: str
    operation: str
    model_name: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: float
    estimated_cost: float
    event_type: str = field(default="generation", init=False)
    timestamp: str = field(default_factory=_utc_timestamp)


@dataclass
class IndexHealthEvent(EventMixin):
    """Index health telemetry emitted out-of-band from query execution."""

    trace_id: str
    store_name: str
    node_count: int
    root_count: int
    content_node_ratio: float
    summary_node_ratio: float
    avg_children_per_node: float
    duplicate_text_ratio: float
    lexical_ready: bool
    vector_ready: bool
    event_type: str = field(default="index_health", init=False)
    timestamp: str = field(default_factory=_utc_timestamp)


@dataclass
class StepEvent(EventMixin):
    """Individual execution step telemetry for detailed tracing."""

    trace_id: str
    step_type: str
    attempt: int
    level: str
    input_data: Dict[str, Any]
    output_data: Dict[str, Any]
    latency_ms: float
    event_type: str = field(default="step", init=False)
    timestamp: str = field(default_factory=_utc_timestamp)
