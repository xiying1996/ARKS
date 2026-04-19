"""Hybrid retriever combining lexical, vector, and reranked retrieval."""

import logging
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from arks.index.node import Node
from arks.index.store import IndexStore
from arks.observability import MetricsCollector, RetrievalEvent
from arks.retrieval.reranker import LLMReranker
from arks.utils.tracing import get_trace_id

logger = logging.getLogger(__name__)


@dataclass
class RetrievalCandidate:
    """A retrieval candidate with its individual and fused scores."""

    node: Node
    bm25_rank: int
    semantic_rank: int
    fused_score: float
    bm25_score: float
    semantic_score: float


@dataclass
class RetrievalResult:
    """Result from hybrid retrieval with candidate details."""

    nodes: List[Node]
    candidates: List[RetrievalCandidate]
    bm25_results: List[Node]
    semantic_results: List[Node]


@dataclass
class RRFExperimentResult:
    """Result from RRF k parameter experiment."""

    k_value: int
    ranked_ids: List[str]
    scores: Dict[str, float]


class HybridRetriever:
    """
    Hybrid retrieval combining BM25 and semantic search.

    Features:
    - Multi-source retrieval with graceful degradation
    - RRF fusion of lexical and vector results
    - Optional LLM reranking on the top fused candidates
    - Bounded in-memory cache for repeated queries
    - RRF k parameter experimentation support
    """

    def __init__(
        self,
        index_store: IndexStore,
        reranker: Optional[LLMReranker] = None,
        alpha: float = 0.5,
        rrf_k: int = 50,
        cache_size: int = 256,
        collector: Optional[MetricsCollector] = None,
    ):
        """
        Initialize hybrid retriever.

        Args:
            index_store: Index store (must have search_nodes for BM25)
            reranker: Optional LLM reranker for refinement
            alpha: Weight hint for BM25 vs embedding (reserved for future use)
            rrf_k: RRF smoothing parameter
            cache_size: Maximum number of retrieval entries to cache
        """
        self._store = index_store
        self._reranker = reranker
        self._alpha = alpha
        self._rrf_k = rrf_k
        self._cache_size = max(cache_size, 1)
        self._collector = collector
        self._cache: OrderedDict[str, List[str]] = OrderedDict()
        self._stats: Dict[str, float] = {
            "requests": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "bm25_failures": 0,
            "embedding_failures": 0,
            "rerank_calls": 0,
            "total_latency_ms": 0.0,
        }

    def retrieve(self, query: str, top_k: int = 10) -> List[Node]:
        """
        Retrieve relevant nodes using hybrid search.

        Args:
            query: Search query
            top_k: Number of results to return

        Returns:
            List of top-k relevant nodes
        """
        result = self.retrieve_with_candidates(query, top_k)
        return result.nodes

    def retrieve_with_candidates(
        self,
        query: str,
        top_k: int = 10,
    ) -> RetrievalResult:
        """
        Retrieve with full candidate info for analysis.

        Args:
            query: Search query
            top_k: Number of results to return

        Returns:
            RetrievalResult with nodes and candidate details
        """
        self._stats["requests"] += 1
        start_time = time.time()
        cache_key = self._cache_key(query, top_k)
        cached = self._get_cached(cache_key)
        if cached is not None:
            nodes = [node for node_id in cached if (node := self._store.get_node(node_id))]
            self._stats["cache_hits"] += 1
            latency_ms = (time.time() - start_time) * 1000
            self._stats["total_latency_ms"] += latency_ms
            self._emit_event(
                query=query,
                top_k=top_k,
                cache_hit=True,
                bm25_results=0,
                embedding_results=0,
                fused_candidates=len(nodes),
                returned_results=len(nodes),
                reranked=False,
                latency_ms=latency_ms,
            )
            return RetrievalResult(
                nodes=nodes,
                candidates=[],
                bm25_results=[],
                semantic_results=[],
            )

        self._stats["cache_misses"] += 1

        bm25_results: List[Node] = []
        embed_results: List[Node] = []

        try:
            bm25_results = self._store.search_nodes(query, top_k * 2)
        except Exception as e:
            self._stats["bm25_failures"] += 1
            logger.warning(f"BM25 search failed: {e}")

        try:
            embed_results = self._store.search_embeddings(query, top_k * 2)
        except Exception as e:
            self._stats["embedding_failures"] += 1
            logger.warning(f"Embedding search failed: {e}")

        if not bm25_results and not embed_results:
            latency_ms = (time.time() - start_time) * 1000
            self._stats["total_latency_ms"] += latency_ms
            self._emit_event(
                query=query,
                top_k=top_k,
                cache_hit=False,
                bm25_results=0,
                embedding_results=0,
                fused_candidates=0,
                returned_results=0,
                reranked=False,
                latency_ms=latency_ms,
            )
            return RetrievalResult(
                nodes=[],
                candidates=[],
                bm25_results=[],
                semantic_results=[],
            )

        fused_ids, candidate_details = self._rrf_fusion_with_details([bm25_results, embed_results])
        candidates: List[Node] = []
        for node_id in fused_ids[: top_k * 2]:
            node = self._store.get_node(node_id)
            if node:
                candidates.append(node)

        if not candidates:
            latency_ms = (time.time() - start_time) * 1000
            self._stats["total_latency_ms"] += latency_ms
            self._emit_event(
                query=query,
                top_k=top_k,
                cache_hit=False,
                bm25_results=len(bm25_results),
                embedding_results=len(embed_results),
                fused_candidates=0,
                returned_results=0,
                reranked=False,
                latency_ms=latency_ms,
            )
            return RetrievalResult(
                nodes=[],
                candidates=[],
                bm25_results=bm25_results,
                semantic_results=embed_results,
            )

        results = candidates[:top_k]
        reranked = False
        if self._reranker:
            self._stats["rerank_calls"] += 1
            results = self._reranker.rerank(query, candidates[:top_k])
            reranked = True

        self._set_cached(cache_key, [node.id for node in results])
        latency_ms = (time.time() - start_time) * 1000
        self._stats["total_latency_ms"] += latency_ms
        self._emit_event(
            query=query,
            top_k=top_k,
            cache_hit=False,
            bm25_results=len(bm25_results),
            embedding_results=len(embed_results),
            fused_candidates=len(candidates),
            returned_results=len(results),
            reranked=reranked,
            latency_ms=latency_ms,
        )

        # Build candidate list for the returned results
        result_candidates = []
        for node in results:
            if node.id in candidate_details:
                detail = candidate_details[node.id]
                result_candidates.append(
                    RetrievalCandidate(
                        node=node,
                        bm25_rank=detail["bm25_rank"],
                        semantic_rank=detail["sem_rank"],
                        fused_score=detail["fused_score"],
                        bm25_score=detail["bm25_score"],
                        semantic_score=detail["sem_score"],
                    )
                )

        return RetrievalResult(
            nodes=results,
            candidates=result_candidates,
            bm25_results=bm25_results,
            semantic_results=embed_results,
        )

    def _rrf_fusion_with_details(
        self,
        results_list: List[List[Node]],
    ) -> Tuple[List[str], Dict[str, Dict]]:
        """
        RRF fusion with detailed score tracking.

        Returns:
            Tuple of (ranked_ids, details_dict)
            details_dict maps node_id to {bm25_rank, sem_rank, fused_score, bm25_score, sem_score}
        """
        scores: Dict[str, float] = {}
        details: Dict[str, Dict] = {}

        bm25_results, sem_results = (
            results_list[0],
            results_list[1] if len(results_list) > 1 else [],
        )

        # Process BM25 results
        for rank, node in enumerate(bm25_results):
            scores.setdefault(node.id, 0.0)
            scores[node.id] += 1.0 / (self._rrf_k + rank + 1)
            if node.id not in details:
                details[node.id] = {
                    "bm25_rank": rank,
                    "sem_rank": -1,
                    "bm25_score": 1.0 / (self._rrf_k + rank + 1),
                    "sem_score": 0.0,
                }
            else:
                details[node.id]["bm25_rank"] = rank
                details[node.id]["bm25_score"] = 1.0 / (self._rrf_k + rank + 1)

        # Process semantic results
        for rank, node in enumerate(sem_results):
            scores.setdefault(node.id, 0.0)
            scores[node.id] += 1.0 / (self._rrf_k + rank + 1)
            if node.id not in details:
                details[node.id] = {
                    "bm25_rank": -1,
                    "sem_rank": rank,
                    "bm25_score": 0.0,
                    "sem_score": 1.0 / (self._rrf_k + rank + 1),
                }
            else:
                details[node.id]["sem_rank"] = rank
                details[node.id]["sem_score"] = 1.0 / (self._rrf_k + rank + 1)

        # Calculate final fused scores and sort
        ranked_ids = sorted(scores.keys(), key=lambda nid: scores[nid], reverse=True)
        for nid in details:
            bm25_s = details[nid].get("bm25_score", 0)
            sem_s = details[nid].get("sem_score", 0)
            details[nid]["fused_score"] = bm25_s + sem_s

        return ranked_ids, details

    def _rrf_fusion(self, results_list: List[List[Node]]) -> List[str]:
        """
        RRF (Reciprocal Rank Fusion) for combining ranked lists.

        Formula: score(d) = Σ 1 / (k + rank_i(d))
        """
        scores: Dict[str, float] = {}

        for results in results_list:
            for rank, node in enumerate(results):
                scores.setdefault(node.id, 0.0)
                scores[node.id] += 1.0 / (self._rrf_k + rank + 1)

        return sorted(scores.keys(), key=lambda node_id: scores[node_id], reverse=True)

    def multi_query_retrieve(
        self,
        queries: List[str],
        top_k: int = 10,
        fusion_top_k: Optional[int] = None,
    ) -> List[Node]:
        """
        Retrieve for multiple queries and fuse results.

        This enables expanded queries to each do independent retrieval,
        then merge results for better recall.

        Args:
            queries: List of queries to retrieve for
            top_k: Number of results per query
            fusion_top_k: Final number of fused results (default: top_k * 2)

        Returns:
            List of fused and ranked nodes from all queries
        """
        if not queries:
            return []

        fusion_top_k = fusion_top_k or top_k * 2

        # Retrieve for each query
        all_results: List[List[Node]] = []
        for query in queries:
            nodes = self.retrieve(query, top_k)
            all_results.append(nodes)

        # Fuse all results using RRF
        fused_ids = self._rrf_fusion(all_results)

        # Build final result list, maintaining fusion order
        node_map = {n.id: n for nodes in all_results for n in nodes}
        fused_results: List[Node] = []
        seen_ids = set()

        for node_id in fused_ids:
            if node_id in node_map and node_id not in seen_ids:
                fused_results.append(node_map[node_id])
                seen_ids.add(node_id)
                if len(fused_results) >= fusion_top_k:
                    break

        return fused_results

    def experiment_rrf_k(
        self,
        query: str,
        k_values: List[int],
        top_k: int = 10,
    ) -> List[RRFExperimentResult]:
        """
        Experiment with different RRF k values for a query.

        Useful for finding optimal k values for different query types.

        Args:
            query: Search query
            k_values: List of k values to experiment with
            top_k: Number of results to return per k value

        Returns:
            List of RRFExperimentResult, one per k value
        """
        # Get raw BM25 and semantic results
        bm25_results = self._store.search_nodes(query, top_k * 2)
        sem_results = self._store.search_embeddings(query, top_k * 2)

        if not bm25_results and not sem_results:
            return [RRFExperimentResult(k_value=k, ranked_ids=[], scores={}) for k in k_values]

        results: List[RRFExperimentResult] = []

        for k in k_values:
            scores: Dict[str, float] = {}
            # BM25 contribution
            for rank, node in enumerate(bm25_results):
                scores.setdefault(node.id, 0.0)
                scores[node.id] += 1.0 / (k + rank + 1)
            # Semantic contribution
            for rank, node in enumerate(sem_results):
                scores.setdefault(node.id, 0.0)
                scores[node.id] += 1.0 / (k + rank + 1)

            ranked_ids = sorted(scores.keys(), key=lambda node_id: scores[node_id], reverse=True)
            results.append(
                RRFExperimentResult(
                    k_value=k,
                    ranked_ids=ranked_ids[:top_k],
                    scores={node_id: scores[node_id] for node_id in ranked_ids[:top_k]},
                )
            )

        return results

    def set_reranker(self, reranker: LLMReranker) -> None:
        """Set or update the reranker."""
        self._reranker = reranker

    @property
    def rrf_k(self) -> int:
        """Get current RRF k value."""
        return self._rrf_k

    def stats_snapshot(self) -> Dict[str, float]:
        """Return retriever stats with derived hit and latency metrics."""
        requests = self._stats["requests"]
        total_latency = self._stats["total_latency_ms"]
        snapshot = dict(self._stats)
        snapshot["cache_hit_rate"] = snapshot["cache_hits"] / requests if requests > 0 else 0.0
        snapshot["avg_latency_ms"] = total_latency / requests if requests > 0 else 0.0
        return snapshot

    def _emit_event(
        self,
        *,
        query: str,
        top_k: int,
        cache_hit: bool,
        bm25_results: int,
        embedding_results: int,
        fused_candidates: int,
        returned_results: int,
        reranked: bool,
        latency_ms: float,
    ) -> None:
        """Emit retrieval telemetry when a collector is configured."""
        if self._collector is None:
            return

        self._collector.emit(
            RetrievalEvent(
                trace_id=get_trace_id() or "",
                query=query,
                top_k=top_k,
                cache_hit=cache_hit,
                bm25_results=bm25_results,
                embedding_results=embedding_results,
                fused_candidates=fused_candidates,
                returned_results=returned_results,
                reranked=reranked,
                latency_ms=latency_ms,
                empty_results=returned_results == 0,
            )
        )

    def _cache_key(self, query: str, top_k: int) -> str:
        """Build a stable cache key for a query."""
        normalized = re.sub(r"\s+", " ", query.strip().lower())
        return f"{top_k}:{normalized}"

    def _get_cached(self, key: str) -> Optional[List[str]]:
        """Return cached retrieval ids and refresh LRU position."""
        if key not in self._cache:
            return None
        value = self._cache.pop(key)
        self._cache[key] = value
        return list(value)

    def _set_cached(self, key: str, value: List[str]) -> None:
        """Insert ids into the bounded cache."""
        if key in self._cache:
            self._cache.pop(key)
        self._cache[key] = list(value)
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
