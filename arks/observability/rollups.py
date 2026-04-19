"""Derived online metrics computed from observability events."""

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, cast


def _event_dict(event: Any) -> Dict[str, Any]:
    """Normalize event objects into dictionaries."""
    if hasattr(event, "to_dict"):
        return cast(Dict[str, Any], event.to_dict())
    return dict(event)


def _mean(values: List[float]) -> float:
    """Return the arithmetic mean."""
    if not values:
        return 0.0
    return sum(values) / len(values)


def _percentile(values: List[float], percentile: float) -> float:
    """Compute a simple percentile for a list of floats."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = (len(ordered) - 1) * percentile
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


@dataclass
class OnlineMetricsSummary:
    """High-signal maintenance metrics for the live system."""

    total_queries: int = 0
    cache_hit_rate: float = 0.0
    first_hit_rate: float = 0.0
    no_results_rate: float = 0.0
    avg_retry_count: float = 0.0
    avg_rewrite_count: float = 0.0
    avg_upgrade_count: float = 0.0
    avg_final_quality: float = 0.0
    avg_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    avg_estimated_cost: float = 0.0
    avg_llm_cost: float = 0.0
    avg_prompt_tokens: float = 0.0
    avg_completion_tokens: float = 0.0
    avg_total_tokens: float = 0.0
    empty_retrieval_rate: float = 0.0
    retriever_cache_hit_rate: float = 0.0
    avg_retrieval_latency_ms: float = 0.0
    budget_rejection_rate: float = 0.0
    path_failure_rate: float = 0.0
    selector_close_call_rate: float = 0.0
    llm_selector_rate: float = 0.0

    @classmethod
    def from_events(cls, events: Iterable[Any]) -> "OnlineMetricsSummary":
        """Build an aggregate summary from raw events."""
        normalized = [_event_dict(event) for event in events]
        queries = [event for event in normalized if event.get("event_type") == "query_completed"]
        retrievals = [event for event in normalized if event.get("event_type") == "retrieval"]
        selectors = [event for event in normalized if event.get("event_type") == "selector"]
        paths = [event for event in normalized if event.get("event_type") == "search_path"]

        summary = cls(total_queries=len(queries))
        if queries:
            summary.cache_hit_rate = _mean(
                [1.0 if event["cache_hit"] else 0.0 for event in queries]
            )
            summary.first_hit_rate = _mean(
                [1.0 if event["first_round_hit"] else 0.0 for event in queries]
            )
            summary.no_results_rate = _mean(
                [1.0 if event["no_results"] else 0.0 for event in queries]
            )
            summary.avg_retry_count = _mean([float(event["retry_count"]) for event in queries])
            summary.avg_rewrite_count = _mean([float(event["rewrite_count"]) for event in queries])
            summary.avg_upgrade_count = _mean([float(event["upgrade_count"]) for event in queries])
            summary.avg_final_quality = _mean([float(event["quality_score"]) for event in queries])
            latencies = [float(event["total_latency_ms"]) for event in queries]
            summary.avg_latency_ms = _mean(latencies)
            summary.p95_latency_ms = _percentile(latencies, 0.95)
            summary.avg_estimated_cost = _mean(
                [float(event["estimated_cost"]) for event in queries]
            )
            summary.avg_llm_cost = _mean([float(event["llm_cost"]) for event in queries])
            summary.avg_prompt_tokens = _mean([float(event["prompt_tokens"]) for event in queries])
            summary.avg_completion_tokens = _mean(
                [float(event["completion_tokens"]) for event in queries]
            )
            summary.avg_total_tokens = _mean([float(event["total_tokens"]) for event in queries])

        if retrievals:
            summary.empty_retrieval_rate = _mean(
                [1.0 if event["empty_results"] else 0.0 for event in retrievals]
            )
            summary.retriever_cache_hit_rate = _mean(
                [1.0 if event["cache_hit"] else 0.0 for event in retrievals]
            )
            summary.avg_retrieval_latency_ms = _mean(
                [float(event["latency_ms"]) for event in retrievals]
            )

        if paths:
            summary.budget_rejection_rate = _mean(
                [1.0 if event["status"] == "budget_rejected" else 0.0 for event in paths]
            )
            summary.path_failure_rate = _mean(
                [1.0 if event["status"] == "failed" else 0.0 for event in paths]
            )

        competitive_selectors = [
            event for event in selectors if int(event["valid_candidate_count"]) > 1
        ]
        if competitive_selectors:
            summary.selector_close_call_rate = _mean(
                [1.0 if float(event["score_gap"]) < 0.1 else 0.0 for event in competitive_selectors]
            )
            summary.llm_selector_rate = _mean(
                [1.0 if event["llm_used"] else 0.0 for event in competitive_selectors]
            )

        return summary
