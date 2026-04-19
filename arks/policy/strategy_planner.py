"""Strategy planner for selecting search paths."""

import logging
from typing import List

from arks.domain.query import QueryLevel
from arks.models.base import BaseLLMClient

logger = logging.getLogger(__name__)


class StrategyPlanner:
    """
    Plans which strategies to use for a query.

    Decides the combination of L1/L2/L3 strategies
    based on query analysis.
    """

    def __init__(self, router_client: BaseLLMClient):
        self._router = router_client

    def plan(self, query: str) -> List[QueryLevel]:
        """
        Plan strategies for the query.

        Returns a list of strategies to use.
        The first is primary, others are backup/additional.

        Args:
            query: User query

        Returns:
            List of QueryLevel strategies
        """
        # Use router to get initial classification
        try:
            level = self._router.classify(query)
        except Exception as e:
            logger.warning(f"Router classify failed: {e}, defaulting to L2")
            level = 2  # Default to L2

        if level == 1:
            return self.strategies_for(QueryLevel.L1)
        if level == 2:
            return self.strategies_for(QueryLevel.L2)
        return self.strategies_for(QueryLevel.L3)

    def strategies_for(self, level: QueryLevel) -> List[QueryLevel]:
        """
        Build the search strategy set for a starting level.

        Args:
            level: Preferred starting level

        Returns:
            Ordered list of strategies to execute this round
        """
        if level == QueryLevel.L1:
            return [QueryLevel.L1, QueryLevel.L2]
        if level == QueryLevel.L2:
            return [QueryLevel.L2, QueryLevel.L3]
        return [QueryLevel.L3]

    def upgrade(self, current: QueryLevel) -> QueryLevel:
        """
        Get upgraded strategy level.

        Args:
            current: Current level

        Returns:
            Next level up
        """
        if current == QueryLevel.L1:
            return QueryLevel.L2
        elif current == QueryLevel.L2:
            return QueryLevel.L3
        return QueryLevel.L3

    def downgrade(self, current: QueryLevel) -> QueryLevel:
        """
        Get downgraded strategy level.

        Args:
            current: Current level

        Returns:
            Next level down
        """
        if current == QueryLevel.L3:
            return QueryLevel.L2
        elif current == QueryLevel.L2:
            return QueryLevel.L1
        return QueryLevel.L1
