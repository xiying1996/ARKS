"""Policy engine for core decision making."""

from dataclasses import dataclass
from typing import Any, List, Optional

from arks.evaluator.action_planner import ActionPlan
from arks.memory.context import ExecutionContext

from arks.domain.query import QueryLevel
from arks.models.deepseek_r1 import EvaluationResult
from arks.policy.budget_allocator import BudgetAllocator, BudgetAllocation
from arks.policy.strategy_planner import StrategyPlanner


@dataclass
class SearchPlan:
    """
    Search plan from policy engine.

    Attributes:
        query: Query to search
        strategies: Strategies to use
        budget: Budget allocation
        max_concurrent: Max concurrent searches
    """

    query: str
    strategies: List[QueryLevel]
    budget: BudgetAllocation
    max_concurrent: int = 3


@dataclass
class PolicyDecision:
    """
    Policy decision for current step.

    Attributes:
        action: Action to take (retry, rewrite, upgrade, stop)
        strategy: Strategy to use for the next round
        rewrite_query: Optional rewritten query
        reason: Reason for decision
    """

    action: str
    strategy: QueryLevel
    rewrite_query: Optional[str] = None
    reason: str = ""


@dataclass
class StopPolicy:
    """
    Policy for early stopping decisions.

    Attributes:
        quality_threshold: Minimum quality score to stop early
        min_results: Minimum number of results before considering stop
        cost_ratio_threshold: Budget consumption ratio to trigger stop
    """

    quality_threshold: float = 0.85
    min_results: int = 2
    cost_ratio_threshold: float = 0.8


class PolicyEngine:
    """
    Core policy engine for decision making.

    Replaces the old Router as the central decision center.
    Responsible for:
    - Planning search strategies
    - Budget allocation
    - Early stop decisions
    """

    def __init__(
        self,
        strategy_planner: StrategyPlanner,
        budget_allocator: BudgetAllocator,
        max_budget: float = 0.05,
        max_concurrent: int = 3,
        stop_policy: Optional[StopPolicy] = None,
        max_retries_per_level: int = 2,
        max_total_retries: int = 5,
    ):
        self._planner = strategy_planner
        self._budget_allocator = budget_allocator
        self._max_budget = max_budget
        self._max_concurrent = max_concurrent
        self._stop_policy = stop_policy or StopPolicy()
        self._max_retries_per_level = max_retries_per_level
        self._max_total_retries = max_total_retries
        self._total_cost = 0.0

    @property
    def remaining_budget(self) -> float:
        """Return the remaining global execution budget."""
        return max(self._max_budget - self._total_cost, 0.0)

    @property
    def spent_budget(self) -> float:
        """Return the budget already spent by executed rounds."""
        return self._total_cost

    def plan(
        self,
        query: str,
        preferred_level: Optional[QueryLevel] = None,
    ) -> SearchPlan:
        """
        Create a search plan for the query.

        Args:
            query: User query
            preferred_level: Optional strategy level override for retries/upgrades

        Returns:
            SearchPlan with strategies and budget
        """
        if preferred_level is not None:
            strategies = self._planner.strategies_for(preferred_level)
        else:
            strategies = self._planner.plan(query)
        complexity = self._budget_allocator.estimate_complexity(query)
        budget = self._budget_allocator.allocate(complexity)

        return SearchPlan(
            query=query, strategies=strategies, budget=budget, max_concurrent=self._max_concurrent
        )

    def decide(
        self,
        ctx: ExecutionContext,
        eval_result: Optional[EvaluationResult] = None,
        action_plan: Optional[ActionPlan] = None,
        retries_on_level: int = 0,
        total_retries: int = 0,
    ) -> PolicyDecision:
        """
        Make a decision based on current context.

        Args:
            ctx: Current execution context
            eval_result: Optional evaluation result
            action_plan: Action plan derived from evaluation issues
            retries_on_level: Number of retries already used on current level
            total_retries: Number of retries/upgrades already used overall

        Returns:
            PolicyDecision for next action
        """
        # Check budget
        if self.remaining_budget <= 0:
            return PolicyDecision(
                action="stop", strategy=ctx.current_level, reason="budget_exhausted"
            )

        # Initial decision if no evaluation
        if eval_result is None:
            return PolicyDecision(action="retry", strategy=ctx.current_level, reason="initial")

        if total_retries >= self._max_total_retries:
            return PolicyDecision(
                action="stop", strategy=ctx.current_level, reason="max_total_retries"
            )

        # Check if quality is satisfactory
        if eval_result.should_stop() or (
            eval_result.overall >= self._stop_policy.quality_threshold and not eval_result.issues
        ):
            return PolicyDecision(
                action="stop", strategy=ctx.current_level, reason="quality_satisfactory"
            )

        action_plan = action_plan or ActionPlan()

        if action_plan.needs_rewrite and retries_on_level < self._max_retries_per_level:
            return PolicyDecision(
                action="rewrite", strategy=ctx.current_level, reason="rewrite_from_issues"
            )

        # Check if needs deeper retrieval
        if action_plan.needs_deeper_retrieval or eval_result.needs_explore():
            upgraded = self._planner.upgrade(ctx.current_level)
            if upgraded != ctx.current_level:
                return PolicyDecision(
                    action="upgrade", strategy=upgraded, reason="upgrade_for_exploration"
                )

        if action_plan.needs_rerank and retries_on_level < self._max_retries_per_level:
            return PolicyDecision(
                action="retry", strategy=ctx.current_level, reason="retry_for_rerank"
            )

        if retries_on_level < self._max_retries_per_level:
            return PolicyDecision(
                action="retry", strategy=ctx.current_level, reason="retry_same_level"
            )

        upgraded = self._planner.upgrade(ctx.current_level)
        if upgraded != ctx.current_level:
            return PolicyDecision(
                action="upgrade", strategy=upgraded, reason="upgrade_after_retries"
            )

        return PolicyDecision(action="stop", strategy=ctx.current_level, reason="no_better_action")

    def should_stop_early(self, results: List[Any]) -> bool:
        """
        Check if early stop is warranted using configured StopPolicy.

        Args:
            results: List of search results so far

        Returns:
            True if should stop early
        """
        policy = self._stop_policy

        if len(results) < policy.min_results:
            return False

        # Check for high quality result
        high_quality = [r for r in results if r.quality_score >= policy.quality_threshold]
        if high_quality:
            return True

        # Check budget ratio
        total_cost = sum(r.cost for r in results)
        if self._max_budget > 0:
            if total_cost / self._max_budget >= policy.cost_ratio_threshold:
                return True

        return False

    def set_stop_policy(self, policy: StopPolicy) -> None:
        """Update the stop policy."""
        self._stop_policy = policy

    def record_cost(self, cost: float) -> None:
        """Record a cost for budget tracking."""
        self._total_cost += cost

    def reset_cost(self) -> None:
        """Reset cost counter."""
        self._total_cost = 0.0
