"""L2 tree walk strategy."""

from typing import List

from arks.executor.base import ExecutionResult, StrategyExecutor
from arks.index.node import Node
from arks.index.store import IndexStore
from arks.domain.query import QueryLevel
from arks.models.deepseek_v3 import DeepSeekV3Executor


class L2TreeWalkStrategy(StrategyExecutor):
    """
    L2 strategy: Single-path tree navigation.

    Recursively navigates the tree by showing children summaries
    to the LLM and selecting the most relevant path.
    """

    def __init__(
        self, index_store: IndexStore, executor_client: DeepSeekV3Executor, max_depth: int = 3
    ):
        self._store = index_store
        self._executor = executor_client
        self._max_depth = max_depth

    def execute(self, query: str, nodes: List[Node]) -> ExecutionResult:
        """
        Execute L2 tree walk strategy.

        Starts from provided nodes (usually root) and navigates
        down to find content nodes.

        Args:
            query: User query
            nodes: Starting nodes (usually root nodes)

        Returns:
            ExecutionResult with answer from tree navigation
        """
        if not nodes:
            # Fallback: get root nodes
            nodes = self._store.get_root_nodes()

        # Start tree walk
        result = self._walk(query, nodes, depth=0)

        return result

    def _walk(self, query: str, nodes: List[Node], depth: int) -> ExecutionResult:
        """Recursively walk the tree."""
        if depth >= 3 and any(len(n.summary or "") > 300 for n in nodes):
            # Early stop: deep enough and have detailed summaries
            return self._fallback_answer(query, nodes)

        if depth >= self._max_depth:
            return self._fallback_answer(query, nodes)

        # Find nodes with content
        content_nodes = [n for n in nodes if n.content]
        if content_nodes:
            # Generate from content nodes
            contexts = [n.content for n in content_nodes if n.content]
            response = self._executor.generate_with_context_response(query, contexts)
            return ExecutionResult(
                answer=response.content,
                contexts=contexts,
                level_used=QueryLevel.L2,
                nodes=content_nodes,
                tokens_used=response.total_tokens,
                latency_ms=response.latency_ms,
            )

        # Show summaries to LLM for selection
        summaries = [{"id": n.id, "title": n.title, "summary": n.summary} for n in nodes]

        # Select most relevant child
        selected_id, select_response = self._executor.select_child_with_response(query, summaries)

        # Get selected node and its children
        selected_node = self._store.get_node(selected_id)
        if not selected_node:
            result = self._fallback_answer(query, nodes)
            return self._add_usage(result, select_response)

        # If selected node has content, use it
        if selected_node.content:
            response = self._executor.generate_with_context_response(query, [selected_node.content])
            result = ExecutionResult(
                answer=response.content,
                contexts=[selected_node.content],
                level_used=QueryLevel.L2,
                nodes=[selected_node],
                tokens_used=response.total_tokens,
                latency_ms=response.latency_ms,
            )
            return self._add_usage(result, select_response)

        # Continue walking
        children = self._store.get_children(selected_id)
        if children:
            result = self._walk(query, children, depth + 1)
            return self._add_usage(result, select_response)

        result = self._fallback_answer(query, [selected_node])
        return self._add_usage(result, select_response)

    def _fallback_answer(self, query: str, nodes: List[Node]) -> ExecutionResult:
        """Generate answer from available summaries when depth limit reached."""
        contexts = [n.summary for n in nodes if n.summary]
        if not contexts:
            return ExecutionResult(
                answer="抱歉，无法找到相关内容。",
                contexts=[],
                level_used=QueryLevel.L2,
                nodes=nodes,
            )

        response = self._executor.generate_with_context_response(query, contexts)
        return ExecutionResult(
            answer=response.content,
            contexts=contexts,
            level_used=QueryLevel.L2,
            nodes=nodes,
            tokens_used=response.total_tokens,
            latency_ms=response.latency_ms,
        )

    def _add_usage(
        self,
        result: ExecutionResult,
        response,
    ) -> ExecutionResult:
        """Accumulate selection-model usage into a strategy result."""
        result.tokens_used += response.total_tokens
        result.latency_ms += response.latency_ms
        return result
