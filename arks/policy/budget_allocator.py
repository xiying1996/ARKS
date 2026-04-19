"""Budget allocator for distributing search budget."""

from dataclasses import dataclass
from typing import Dict

from arks.domain.query import QueryLevel


@dataclass
class BudgetAllocation:
    """
    Budget allocation for search paths.

    Attributes:
        per_path: Budget proportion for each level
        total_budget: Total budget in dollars
        retry_budget: Budget reserved for retries
    """

    per_path: Dict[QueryLevel, float]
    total_budget: float
    retry_budget: float

    def get_budget(self, level: QueryLevel) -> float:
        """Get budget for a specific level."""
        return self.total_budget * self.per_path.get(level, 0.1)


class BudgetAllocator:
    """
    Allocates budget based on query complexity.

    Decides how to distribute the total budget across
    different search strategies.
    """

    def __init__(self, default_budget: float = 0.05):
        self._default_budget = default_budget

    def allocate(self, query_complexity: int = 2) -> BudgetAllocation:
        """
        Allocate budget based on query complexity.

        Args:
            query_complexity: 1 (simple), 2 (medium), 3 (complex)

        Returns:
            BudgetAllocation with per-path budget distribution
        """
        if query_complexity == 1:
            # Simple query: favor L1
            return BudgetAllocation(
                per_path={QueryLevel.L1: 0.6, QueryLevel.L2: 0.3, QueryLevel.L3: 0.1},
                total_budget=self._default_budget,
                retry_budget=0.002,
            )
        elif query_complexity == 2:
            # Medium query: balanced L1/L2
            return BudgetAllocation(
                per_path={QueryLevel.L1: 0.2, QueryLevel.L2: 0.5, QueryLevel.L3: 0.3},
                total_budget=self._default_budget,
                retry_budget=0.004,
            )
        else:
            # Complex query: favor L3
            return BudgetAllocation(
                per_path={QueryLevel.L1: 0.1, QueryLevel.L2: 0.2, QueryLevel.L3: 0.7},
                total_budget=self._default_budget * 1.5,
                retry_budget=0.006,
            )

    def estimate_complexity(self, query: str) -> int:
        """
        Estimate query complexity from text.

        Uses simple heuristics based on length and keywords.

        Args:
            query: User query

        Returns:
            Complexity level 1-3
        """
        query_lower = query.lower()

        # Keyword-based complexity
        complex_keywords = [
            "比较",
            "对比",
            "分析",
            "评估",
            "总结",
            "为什么",
            "如何",
            "怎样",
            "区别",
            "pros",
            "cons",
            "advantages",
            "disadvantages",
        ]
        simple_keywords = [
            "谁",
            "哪里",
            "多少",
            "什么时候",
            "what",
            "who",
            "where",
            "when",
            "how many",
        ]

        complex_count = sum(1 for kw in complex_keywords if kw in query_lower)
        simple_count = sum(1 for kw in simple_keywords if kw in query_lower)

        if complex_count > simple_count:
            return 3
        elif simple_count > complex_count:
            return 1

        # Length-based fallback
        if len(query) < 20:
            return 1
        elif len(query) < 50:
            return 2
        return 3
