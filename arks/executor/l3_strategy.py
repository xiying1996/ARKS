"""L3 multi-path beam search strategy."""

import time
from dataclasses import dataclass
from typing import List, Set

from arks.executor.base import ExecutionResult, StrategyExecutor
from arks.index.node import Node
from arks.index.store import IndexStore
from arks.domain.query import QueryLevel
from arks.models.deepseek_v3 import DeepSeekV3Executor
from arks.retrieval.hybrid_retriever import HybridRetriever


@dataclass
class SearchResult:
    """Result from a single search path."""

    level: QueryLevel
    query: str
    answer: str
    quality_score: float
    latency_ms: float
    cost: float
    issues: List[str]


class L3MultiPathStrategy(StrategyExecutor):
    """
    L3 strategy: Multi-path beam search.

    Uses beam search to explore multiple paths simultaneously,
    then synthesizes results from top candidates.
    """

    def __init__(
        self,
        index_store: IndexStore,
        executor_client: DeepSeekV3Executor,
        hybrid_retriever: HybridRetriever,
        beam_width: int = 3,
        max_depth: int = 5,
    ):
        self._store = index_store
        self._executor = executor_client
        self._retriever = hybrid_retriever
        self._beam_width = beam_width
        self._max_depth = max_depth

    def execute(self, query: str, nodes: List[Node]) -> ExecutionResult:
        """
        Execute L3 multi-path search strategy.

        Uses beam search to explore multiple paths and
        synthesizes the best results.

        Args:
            query: User query
            nodes: Initial nodes (usually from root or retrieval)

        Returns:
            ExecutionResult with synthesized answer
        """
        start_time = time.time()

        # If we have initial nodes, use them as starting point
        if nodes:
            # Use hybrid retrieval to get initial candidates
            initial = self._retriever.retrieve(query, top_k=self._beam_width)
        else:
            # Start from root
            initial = self._store.get_root_nodes()

        # Beam search
        paths, beam_tokens, beam_latency_ms = self._beam_search(query, initial, depth=0)

        # Collect content from all paths
        all_contents = []
        all_nodes = []
        seen_ids: Set[str] = set()

        for path in paths:
            for node_id in path:
                if node_id in seen_ids:
                    continue
                seen_ids.add(node_id)

                node = self._store.get_node(node_id)
                if node:
                    all_nodes.append(node)
                    if node.content:
                        all_contents.append(node.content)

        if not all_contents:
            # Fallback to summaries
            for node in all_nodes:
                if node.summary:
                    all_contents.append(node.summary)

        if not all_contents:
            return ExecutionResult(
                answer="抱歉，没有找到相关信息。",
                contexts=[],
                level_used=QueryLevel.L3,
                nodes=all_nodes,
            )

        # Synthesize answer
        response = self._executor.synthesize_response(query, all_contents)

        elapsed = time.time() - start_time

        return ExecutionResult(
            answer=response.content,
            contexts=all_contents,
            level_used=QueryLevel.L3,
            nodes=all_nodes,
            tokens_used=beam_tokens + response.total_tokens,
            latency_ms=max(elapsed * 1000, beam_latency_ms + response.latency_ms),
        )

    def _beam_search(
        self, query: str, nodes: List[Node], depth: int
    ) -> tuple[List[List[str]], int, float]:
        """
        Perform beam search to find top-k paths.

        Returns:
            List of paths, each path is a list of node IDs
        """
        if depth >= self._max_depth or not nodes:
            return [[n.id] for n in nodes[: self._beam_width]], 0, 0.0

        total_tokens = 0
        total_latency_ms = 0.0
        # Score and rank children
        scored = []
        for node in nodes:
            # Get children for scoring
            children = self._store.get_children(node.id)
            if not children:
                # Leaf node - score by relevance to query
                score, response = self._executor.score_relevance_with_response(query, node.summary)
                total_tokens += response.total_tokens
                total_latency_ms += response.latency_ms
                scored.append((score, [node.id]))
            else:
                # Score by relevance
                score, response = self._executor.score_relevance_with_response(query, node.summary)
                total_tokens += response.total_tokens
                total_latency_ms += response.latency_ms
                scored.append((score, [node.id]))

        # Sort by score descending
        scored.sort(key=lambda x: x[0], reverse=True)

        # Take top-k
        top_k = scored[: self._beam_width]

        # Expand paths
        result_paths = []
        for score, path in top_k:
            last_node_id = path[-1]
            last_node = self._store.get_node(last_node_id)

            if last_node:
                children = self._store.get_children(last_node_id)
                if children:
                    # Recursively expand
                    sub_paths, sub_tokens, sub_latency_ms = self._beam_search(
                        query,
                        children,
                        depth + 1,
                    )
                    total_tokens += sub_tokens
                    total_latency_ms += sub_latency_ms
                    for sub_path in sub_paths:
                        result_paths.append(path + sub_path)
                else:
                    # Leaf node - end of path
                    result_paths.append(path)

        # If no paths were generated, use top-k initial nodes
        if not result_paths:
            result_paths = [[n.id] for n in nodes[: self._beam_width]]

        return result_paths, total_tokens, total_latency_ms
