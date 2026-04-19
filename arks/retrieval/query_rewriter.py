"""Query rewriter for expanding and decomposing queries."""

import json
import re
from collections import OrderedDict
from typing import Dict, List, Tuple

from arks.models.base import BaseLLMClient


class QueryRewriter:
    """
    Query understanding layer.

    Handles query expansion, decomposition, and rewriting.
    Adds bounded in-memory caches to avoid repeated LLM calls.
    """

    def __init__(self, llm_client: BaseLLMClient, cache_size: int = 256):
        self._llm = llm_client
        self._cache_size = max(cache_size, 1)
        self._expand_cache: OrderedDict[str, List[str]] = OrderedDict()
        self._decompose_cache: OrderedDict[str, List[str]] = OrderedDict()
        self._rewrite_cache: OrderedDict[Tuple[str, str], str] = OrderedDict()
        self._stats: Dict[str, float] = {
            "expand_requests": 0,
            "expand_cache_hits": 0,
            "decompose_requests": 0,
            "decompose_cache_hits": 0,
            "rewrite_requests": 0,
            "rewrite_cache_hits": 0,
            "deduplicated_queries": 0,
        }

    def expand(self, query: str) -> List[str]:
        """
        Expand query into multiple search queries.

        Used for parallel search from different angles.

        Args:
            query: Original query

        Returns:
            List of 2-4 expanded queries
        """
        self._stats["expand_requests"] += 1
        cache_key = self._normalize_query(query)
        cached = self._get_cached(self._expand_cache, cache_key)
        if cached is not None:
            self._stats["expand_cache_hits"] += 1
            return list(cached)

        prompt = f"""原问题：{query}

生成 1-2 个与原问题**高度相似**的变体查询（80%以上相似度）。
避免生成过于宽泛或偏离主题的查询。
只有在能帮助找到更多相关信息时才生成。

输出 JSON 数组格式：["变体1", ...]  或 [] 如果原查询已经很清晰"""

        response = self._llm.generate(prompt, _observability_operation="expand_query")
        try:
            queries = json.loads(response.content)
        except json.JSONDecodeError:
            queries = [query]

        normalized = self._normalize_query_list(queries, original=query)
        self._set_cached(self._expand_cache, cache_key, normalized)
        return list(normalized)

    def decompose(self, query: str) -> List[str]:
        """
        Decompose complex query into sub-questions.

        Args:
            query: Potentially complex query

        Returns:
            List of decomposed queries
        """
        self._stats["decompose_requests"] += 1
        cache_key = self._normalize_query(query)
        cached = self._get_cached(self._decompose_cache, cache_key)
        if cached is not None:
            self._stats["decompose_cache_hits"] += 1
            return list(cached)

        prompt = f"""问题：{query}

请判断是否需要分解为多个子问题。
如果需要，以JSON数组格式输出分解后的子问题。
如果不需要，直接返回 [原问题]。

输出格式：["子问题1", "子问题2", ...]"""

        response = self._llm.generate(prompt, _observability_operation="decompose_query")
        try:
            queries = json.loads(response.content)
        except json.JSONDecodeError:
            queries = [query]

        normalized = self._normalize_query_list(queries, original=query)
        self._set_cached(self._decompose_cache, cache_key, normalized)
        return list(normalized)

    def rewrite(self, query: str, hint: str = "") -> str:
        """
        Rewrite query to make it clearer.

        Args:
            query: Original query
            hint: Optional hint for improvement

        Returns:
            Rewritten query
        """
        if not hint:
            return query

        self._stats["rewrite_requests"] += 1
        cache_key = (self._normalize_query(query), self._normalize_query(hint))
        cached = self._get_cached(self._rewrite_cache, cache_key)
        if cached is not None:
            self._stats["rewrite_cache_hits"] += 1
            return str(cached)

        prompt = f"""原问题：{query}

改进提示：{hint}

请根据改进提示重写问题，使其更清晰。
只输出重写后的问题，不要有其他文字。"""

        response = self._llm.generate(prompt, _observability_operation="rewrite_query")
        rewritten = response.content.strip()
        rewritten = rewritten if rewritten else query
        self._set_cached(self._rewrite_cache, cache_key, rewritten)
        return rewritten

    def stats_snapshot(self) -> Dict[str, float]:
        """Return a copy of current cache and request stats."""
        return dict(self._stats)

    def _normalize_query(self, query: str) -> str:
        """Normalize a query string for stable cache keys."""
        return re.sub(r"\s+", " ", (query or "").strip())

    def _normalize_query_list(self, queries: List[str], original: str) -> List[str]:
        """Deduplicate and sanitize query lists while preserving order."""
        normalized: List[str] = []
        seen = set()

        for candidate in [original] + list(queries or []):
            clean = self._normalize_query(str(candidate))
            if not clean:
                continue
            key = clean.lower()
            if key in seen:
                self._stats["deduplicated_queries"] += 1
                continue
            seen.add(key)
            normalized.append(clean)

        return normalized[:4] if normalized else [original]

    def _get_cached(self, cache, key):
        """Return cached item and refresh LRU position."""
        if key not in cache:
            return None
        value = cache.pop(key)
        cache[key] = value
        return value

    def _set_cached(self, cache, key, value) -> None:
        """Insert item into a bounded LRU cache."""
        if key in cache:
            cache.pop(key)
        cache[key] = value
        while len(cache) > self._cache_size:
            cache.popitem(last=False)
