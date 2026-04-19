"""Collector and trace-level usage aggregation for observability events."""

from collections import defaultdict
from dataclasses import dataclass
from threading import Lock
from typing import Any, Dict, Iterable, Optional

from arks.observability.events import GenerationEvent, IndexHealthEvent


def estimate_token_cost(
    prompt_tokens: int,
    completion_tokens: int,
    input_rate_per_million: float = 0.27,
    output_rate_per_million: float = 1.10,
) -> float:
    """Estimate token cost with configurable per-million rates."""
    return (
        (max(prompt_tokens, 0) * input_rate_per_million)
        + (max(completion_tokens, 0) * output_rate_per_million)
    ) / 1_000_000


@dataclass
class TraceUsageSummary:
    """Aggregated LLM usage for a single trace."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost: float = 0.0


class MetricsCollector:
    """Dispatch observability events to one or more sinks."""

    def __init__(self, sinks: Optional[Iterable[Any]] = None):
        self._sinks = list(sinks or [])
        self._lock = Lock()
        self._trace_usage: Dict[str, TraceUsageSummary] = defaultdict(TraceUsageSummary)

    def emit(self, event: Any) -> None:
        """Emit an event to every configured sink."""
        if event is None:
            return

        with self._lock:
            if isinstance(event, GenerationEvent):
                usage = self._trace_usage[event.trace_id]
                usage.prompt_tokens += event.prompt_tokens
                usage.completion_tokens += event.completion_tokens
                usage.total_tokens += event.total_tokens
                usage.estimated_cost += event.estimated_cost

            for sink in self._sinks:
                sink.emit(event)

    def extend(self, events: Iterable[Any]) -> None:
        """Emit multiple events."""
        for event in events:
            self.emit(event)

    def trace_usage(self, trace_id: str) -> TraceUsageSummary:
        """Return a copy of the aggregated LLM usage for a trace."""
        usage = self._trace_usage.get(trace_id, TraceUsageSummary())
        return TraceUsageSummary(
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
            estimated_cost=usage.estimated_cost,
        )

    def emit_index_health(
        self,
        store: Any,
        *,
        trace_id: str = "",
        store_name: str = "",
    ) -> None:
        """Emit an index health snapshot when the store exposes one."""
        if not hasattr(store, "health_snapshot"):
            return

        snapshot = getattr(store, "health_snapshot")()
        self.emit(
            IndexHealthEvent(
                trace_id=trace_id,
                store_name=store_name or store.__class__.__name__,
                node_count=int(snapshot.get("node_count", 0)),
                root_count=int(snapshot.get("root_count", 0)),
                content_node_ratio=float(snapshot.get("content_node_ratio", 0.0)),
                summary_node_ratio=float(snapshot.get("summary_node_ratio", 0.0)),
                avg_children_per_node=float(snapshot.get("avg_children_per_node", 0.0)),
                duplicate_text_ratio=float(snapshot.get("duplicate_text_ratio", 0.0)),
                lexical_ready=bool(snapshot.get("lexical_ready", False)),
                vector_ready=bool(snapshot.get("vector_ready", False)),
            )
        )
