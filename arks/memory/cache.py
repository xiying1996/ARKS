"""Answer cache for avoiding redundant computation."""

import hashlib
from typing import Dict, Optional


class AnswerCache:
    """
    Simple LRU cache for query answers.

    Avoids redundant computation for similar/identical queries.
    """

    def __init__(self, max_size: int = 1000):
        self._cache: Dict[str, str] = {}
        self._access_count: Dict[str, int] = {}
        self._max_size = max_size

    def get(self, query: str) -> Optional[str]:
        """
        Get cached answer for query.

        Args:
            query: User query

        Returns:
            Cached answer if exists, None otherwise
        """
        key = self._hash_query(query)
        if key in self._cache:
            self._access_count[key] += 1
            return self._cache[key]
        return None

    def put(self, query: str, answer: str) -> None:
        """
        Cache an answer for query.

        Args:
            query: User query
            answer: Answer to cache
        """
        key = self._hash_query(query)

        # Evict if at capacity
        if len(self._cache) >= self._max_size and key not in self._cache:
            self._evict_lru()

        self._cache[key] = answer
        self._access_count[key] = 0

    def _evict_lru(self) -> None:
        """Evict least recently used entry."""
        if not self._access_count:
            return
        lru_key = min(self._access_count, key=lambda k: self._access_count.get(k, 0))
        del self._cache[lru_key]
        del self._access_count[lru_key]

    def _hash_query(self, query: str) -> str:
        """Create a hash key for query."""
        return hashlib.md5(query.encode()).hexdigest()

    def clear(self) -> None:
        """Clear the cache."""
        self._cache.clear()
        self._access_count.clear()

    def size(self) -> int:
        """Get current cache size."""
        return len(self._cache)
