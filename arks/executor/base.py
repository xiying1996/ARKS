"""Base executor and execution result."""

import logging
from dataclasses import dataclass, field
from typing import List, Optional

from arks.index.node import Node
from arks.domain.query import QueryLevel

logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    """
    Result from executing a search strategy.

    Attributes:
        answer: Generated answer text
        contexts: Source content used for answer
        level_used: Which strategy level was used
        tokens_used: Total tokens consumed
        latency_ms: Time taken in milliseconds
    """

    answer: str
    contexts: List[str]
    level_used: QueryLevel
    nodes: List[Node] = field(default_factory=list)
    tokens_used: int = 0
    latency_ms: float = 0.0

    @property
    def context_texts(self) -> List[str]:
        """Get context texts (content from nodes)."""
        texts = []
        for node in self.nodes:
            if node.content:
                texts.append(node.content)
            elif node.summary:
                texts.append(node.summary)
        return texts


class StrategyExecutor:
    """
    Base class for strategy executors.

    Each strategy (L1, L2, L3) implements the execute method
    to retrieve and generate answers.
    """

    def execute(self, query: str, nodes: List[Node]) -> ExecutionResult:
        """
        Execute the strategy.

        Args:
            query: User query
            nodes: Retrieved nodes from index

        Returns:
            ExecutionResult with answer and metadata
        """
        raise NotImplementedError

    def execute_with_fallback(
        self, query: str, nodes: List[Node], fallback_executor: Optional["StrategyExecutor"] = None
    ) -> ExecutionResult:
        """
        Execute with fallback to another executor on failure.

        Args:
            query: User query
            nodes: Retrieved nodes from index
            fallback_executor: Fallback executor to use if this one fails

        Returns:
            ExecutionResult with answer and metadata
        """
        try:
            return self.execute(query, nodes)
        except Exception as e:
            logger.warning(f"L1Strategy.execute failed: {e}, trying fallback")
            if fallback_executor is not None:
                try:
                    return fallback_executor.execute(query, nodes)
                except Exception as e2:
                    logger.warning(f"Fallback executor also failed: {e2}")
            # Return graceful degradation result
            return ExecutionResult(
                answer="抱歉，处理过程中出现错误。", contexts=[], level_used=self._get_level()
            )

    def _get_level(self) -> QueryLevel:
        """Get the query level for this executor. Override in subclasses."""
        return QueryLevel.L1
