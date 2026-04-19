"""Query history for knowledge accumulation."""

from datetime import datetime
from typing import List, Optional

from arks.memory.cache import AnswerCache
from arks.memory.context import QueryRecord

from arks.domain.query import QueryLevel


class QueryHistory:
    """
    Query history for tracking past queries and answers.

    Supports finding similar queries for context.
    """

    def __init__(self, max_size: int = 100):
        self._history: List[QueryRecord] = []
        self._max_size = max_size

    def add(self, record: QueryRecord) -> None:
        """
        Add a query record to history.

        Args:
            record: QueryRecord to add
        """
        self._history.append(record)
        if len(self._history) > self._max_size:
            self._history.pop(0)

    def get_recent(self, n: int = 5) -> List[QueryRecord]:
        """
        Get the n most recent query records.

        Args:
            n: Number of records to return

        Returns:
            List of recent QueryRecords
        """
        return self._history[-n:]

    def find_similar(self, query: str) -> Optional[QueryRecord]:
        """
        Find a similar query in history.

        Uses simple substring matching for MVP.
        Can be upgraded to embedding-based similarity.

        Args:
            query: Query to find similar

        Returns:
            Most similar QueryRecord if found, None otherwise
        """
        for record in reversed(self._history):
            if self._is_similar(query, record.query):
                return record
        return None

    def _is_similar(self, q1: str, q2: str) -> bool:
        """
        Check if two queries are similar.

        Simple implementation: checks if one is substring of other.
        """
        q1_lower = q1.lower()
        q2_lower = q2.lower()
        return q1_lower in q2_lower or q2_lower in q1_lower

    def get_all(self) -> List[QueryRecord]:
        """Get all query records."""
        return list(self._history)

    def clear(self) -> None:
        """Clear history."""
        self._history.clear()

    def size(self) -> int:
        """Get history size."""
        return len(self._history)


class Memory:
    """
    Combined memory system with cache and history.
    """

    def __init__(self, cache_size: int = 1000, history_size: int = 100):
        self.cache = AnswerCache(max_size=cache_size)
        self.history = QueryHistory(max_size=history_size)

    def get_cached_or_similar(self, query: str) -> Optional[str]:
        """
        Get cached answer or find similar query.

        Args:
            query: User query

        Returns:
            Cached or similar answer if found
        """
        # Try cache first
        cached = self.cache.get(query)
        if cached:
            return cached

        # Try similar in history
        similar = self.history.find_similar(query)
        if similar:
            return similar.answer

        return None

    def store(self, query: str, answer: str, quality_score: float, level: QueryLevel) -> None:
        """
        Store query and answer in both cache and history.

        Args:
            query: User query
            answer: Generated answer
            quality_score: Quality score
            level: Query level used
        """
        self.cache.put(query, answer)
        self.history.add(
            QueryRecord(
                query=query,
                answer=answer,
                quality_score=quality_score,
                level=level,
                timestamp=datetime.now(),
            )
        )
