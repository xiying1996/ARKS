"""L1 vector search strategy."""

from typing import List

from arks.executor.base import ExecutionResult, StrategyExecutor
from arks.index.node import Node
from arks.domain.query import QueryLevel
from arks.models.deepseek_v3 import DeepSeekV3Executor


class L1VectorStrategy(StrategyExecutor):
    """
    L1 strategy: Direct vector/BM25 search.

    Uses BM25 search to find top-k relevant nodes,
    then generates answer directly.
    """

    def __init__(self, executor_client: DeepSeekV3Executor, top_k: int = 5):
        self._executor = executor_client
        self._top_k = top_k

    def execute(self, query: str, nodes: List[Node]) -> ExecutionResult:
        """
        Execute L1 vector search strategy.

        Args:
            query: User query
            nodes: Retrieved nodes from BM25 search

        Returns:
            ExecutionResult with answer
        """
        # Take top-k nodes
        top_nodes = nodes[: self._top_k]

        # Extract content from nodes
        contexts = []
        for node in top_nodes:
            if node.content:
                contexts.append(node.content)
            elif node.summary:
                contexts.append(node.summary)

        if not contexts:
            return ExecutionResult(
                answer="抱歉，没有找到相关信息。",
                contexts=[],
                level_used=QueryLevel.L1,
                nodes=top_nodes,
            )

        # Generate answer with context
        response = self._executor.generate_with_context_response(query, contexts)

        return ExecutionResult(
            answer=response.content,
            contexts=contexts,
            level_used=QueryLevel.L1,
            nodes=top_nodes,
            tokens_used=response.total_tokens,
            latency_ms=response.latency_ms,
        )
