"""Metrics sinks for local testing and durable event logging."""

import json
from pathlib import Path
from threading import Lock
from typing import Any, List


class InMemoryMetricsSink:
    """Keep all emitted events in memory."""

    def __init__(self):
        self.events: List[Any] = []

    def emit(self, event: Any) -> None:
        self.events.append(event)


class JSONLMetricsSink:
    """Append events to a JSONL file for offline analysis."""

    def __init__(self, path: str):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()

    def emit(self, event: Any) -> None:
        payload = event.to_dict() if hasattr(event, "to_dict") else dict(event)
        line = json.dumps(payload, ensure_ascii=False)
        with self._lock:
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
