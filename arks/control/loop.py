"""Main control loop for ARKS."""

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, cast

from arks.evaluator.action_planner import ActionPlanner
from arks.memory.context import ExecutionContext, Step
from arks.models.deepseek_r1 import EvaluationResult
from arks.observability import MetricsCollector, QueryCompletedEvent, RoundCompletedEvent, StepEvent

from arks.domain.query import QueryLevel
from arks.memory import Memory
from arks.policy.engine import PolicyEngine
from arks.retrieval.query_rewriter import QueryRewriter
from arks.search.answer_selector import AnswerSelector, CompetitionResult
from arks.search.parallel_engine import ParallelSearchEngine, SearchResult
from arks.utils.tracing import TraceContext, create_logger, generate_trace_id


@dataclass
class RoundMetrics:
    """Per-round execution metrics for observability."""

    attempt: int
    query: str
    level: QueryLevel
    strategies: list[str]
    decomposed_queries: int
    expanded_queries: int
    results: int
    valid_results: int
    selected_score: float
    round_cost: float
    round_latency_ms: float
    decision: str
    reason: str


@dataclass
class QueryMetrics:
    """Aggregated metrics for a full query execution."""

    trace_id: str
    total_attempts: int = 0
    total_cost: float = 0.0
    total_latency_ms: float = 0.0
    remaining_budget: float = 0.0
    rewrite_count: int = 0
    upgrade_count: int = 0
    retry_count: int = 0
    cache_hit: bool = False
    first_round_hit: bool = False
    no_results: bool = False
    llm_cost: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    rounds: list[RoundMetrics] = field(default_factory=list)
    components: Dict[str, Dict[str, Any]] = field(default_factory=dict)


@dataclass
class QueryResponse:
    """
    Final response from the system.

    Attributes:
        answer: Selected answer
        quality_score: Quality score of answer
        level: Strategy level that produced answer
        issues: Issues found during evaluation
        steps: Execution trace
        terminated_reason: Why processing stopped
        from_cache: Whether answer was from cache
        metrics: Structured execution metrics
    """

    answer: str
    quality_score: float
    level: QueryLevel
    issues: list
    steps: list
    terminated_reason: str
    from_cache: bool = False
    metrics: Optional[QueryMetrics] = None


class MainLoop:
    """
    ARKS v3 Main Loop.

    Orchestrates the full pipeline:
    1. Query expansion
    2. Policy planning
    3. Parallel search
    4. Evaluation-driven control decisions
    """

    def __init__(
        self,
        query_rewriter: QueryRewriter,
        policy_engine: PolicyEngine,
        parallel_engine: ParallelSearchEngine,
        answer_selector: AnswerSelector,
        memory: Optional[Memory] = None,
        collector: Optional[MetricsCollector] = None,
    ):
        self._rewriter = query_rewriter
        self._policy = policy_engine
        self._engine = parallel_engine
        self._selector = answer_selector
        self._memory = memory or Memory()
        self._collector = collector
        self._logger = create_logger("MainLoop")

    async def run(self, query: str) -> QueryResponse:
        """
        Run the full pipeline for a query.

        Args:
            query: User query

        Returns:
            QueryResponse with answer and metadata
        """
        trace_id = generate_trace_id()
        ctx = ExecutionContext(query=query, trace_id=trace_id)
        start_rewriter_stats = self._get_component_stats(self._rewriter)
        start_engine_stats = self._get_component_stats(self._engine)

        with TraceContext("MainLoop.run", trace_id):
            self._policy.reset_cost()
            return await self._execute_pipeline(
                query=query,
                ctx=ctx,
                start_rewriter_stats=start_rewriter_stats,
                start_engine_stats=start_engine_stats,
            )

    async def _execute_pipeline(
        self,
        query: str,
        ctx: ExecutionContext,
        start_rewriter_stats: Dict[str, Any],
        start_engine_stats: Dict[str, Any],
    ) -> QueryResponse:
        """Internal pipeline execution with trace context."""
        trace_id = ctx.trace_id
        metrics = QueryMetrics(trace_id=trace_id)

        self._logger.info("Starting query execution", query=query[:100], trace_id=trace_id)

        cached = self._memory.cache.get(query)
        if cached:
            ctx.add_step(
                Step(
                    type="CACHE_HIT",
                    input={"query": query},
                    output={"answer": cached[:100] + "..."},
                )
            )
            self._logger.info("Cache hit", trace_id=trace_id, query=query[:50])
            metrics.cache_hit = True
            metrics.remaining_budget = self._policy.remaining_budget
            metrics.first_round_hit = False
            metrics.no_results = False
            self._finalize_usage_metrics(metrics)
            metrics.components = {
                "rewriter": self._diff_stats(
                    start_rewriter_stats,
                    self._get_component_stats(self._rewriter),
                ),
                "search_engine": self._diff_stats(
                    start_engine_stats,
                    self._get_component_stats(self._engine),
                ),
            }
            self._emit_query_completed(
                metrics=metrics,
                query=query,
                final_query=query,
                level=QueryLevel.L1,
                terminated_reason="cache_hit",
                quality_score=1.0,
            )
            return QueryResponse(
                answer=cached,
                quality_score=1.0,
                level=QueryLevel.L1,
                issues=[],
                steps=ctx.steps,
                terminated_reason="cache_hit",
                from_cache=True,
                metrics=metrics,
            )

        initial_plan = self._policy.plan(query)
        current_query = query
        current_level = initial_plan.strategies[0] if initial_plan.strategies else QueryLevel.L2
        retries_on_level: Dict[QueryLevel, int] = {level: 0 for level in QueryLevel}
        total_retries = 0
        attempt = 0

        best_answer = "抱歉，没有找到相关信息。"
        best_score = 0.0
        best_level = current_level
        terminated_reason = "no_results"
        final_query = current_query

        while True:
            attempt += 1
            ctx.current_level = current_level

            remaining_budget = self._policy.remaining_budget
            if remaining_budget <= 0:
                terminated_reason = "budget_exhausted"
                break

            decomposed_queries = self._prepare_decomposed_queries(
                query=current_query,
                level=current_level,
            )
            if len(decomposed_queries) > 1:
                ctx.add_step(
                    Step(
                        type="DECOMPOSE",
                        input={"attempt": attempt, "query": current_query},
                        output={"decomposed_queries": decomposed_queries},
                    )
                )

            expanded_queries = self._prepare_round_queries(
                query=current_query,
                level=current_level,
                decomposed_queries=decomposed_queries,
            )
            ctx.add_step(
                Step(
                    type="EXPAND",
                    input={"attempt": attempt, "original": current_query},
                    output={"expanded_queries": expanded_queries},
                )
            )
            self._logger.info(
                "Query expanded",
                trace_id=trace_id,
                attempt=attempt,
                num_expansions=len(expanded_queries),
            )

            plan = self._policy.plan(current_query, preferred_level=current_level)
            round_budget = self._determine_round_budget(
                plan_budget=plan.budget,
                remaining_budget=remaining_budget,
                attempt=attempt,
            )

            ctx.add_step(
                Step(
                    type="PLAN",
                    input={"query": current_query, "attempt": attempt},
                    output={
                        "current_level": f"L{current_level.value}",
                        "strategies": [f"L{s.value}" for s in plan.strategies],
                        "round_budget": f"${round_budget:.4f}",
                        "remaining_budget": f"${remaining_budget:.4f}",
                    },
                )
            )

            self._logger.info(
                "Strategy planned",
                trace_id=trace_id,
                attempt=attempt,
                strategies=[f"L{s.value}" for s in plan.strategies],
                round_budget=round_budget,
                remaining_budget=remaining_budget,
            )

            if round_budget <= 0:
                terminated_reason = "budget_exhausted"
                break

            results = await self._engine.search(
                query=current_query,
                expanded_queries=expanded_queries,
                strategy_levels=plan.strategies,
                trace_id=trace_id,
                total_budget=round_budget,
                budget_allocation=plan.budget,
            )

            round_cost = sum(r.cost for r in results)
            self._policy.record_cost(round_cost)

            for r in results:
                ctx.add_step(
                    Step(
                        type="SEARCH_RESULT",
                        input={
                            "attempt": attempt,
                            "level": f"L{r.level.value}",
                            "query": r.query[:50] + "..." if len(r.query) > 50 else r.query,
                        },
                        output={
                            "quality_score": r.quality_score,
                            "faithfulness": r.faithfulness,
                            "completeness": r.completeness,
                            "cost": f"${r.cost:.6f}",
                            "latency_ms": r.latency_ms,
                            "issues": r.issues,
                        },
                    )
                )
                ctx.add_issues(r.issues)

            self._logger.info(
                "Search completed",
                trace_id=trace_id,
                attempt=attempt,
                num_results=len(results),
                round_cost=round_cost,
                total_cost=self._policy.spent_budget,
            )

            selected_result: Optional[SearchResult] = None
            competition_result: Optional[CompetitionResult] = None
            try:
                competition_result = self._selector.select(results)
                selected_result = self._match_selected_result(results, competition_result)
            except ValueError:
                competition_result = None

            if competition_result is not None:
                ctx.add_step(
                    Step(
                        type="COMPETE",
                        input={"attempt": attempt, "num_candidates": len(results)},
                        output={
                            "selected_level": f"L{competition_result.selected_level.value}",
                            "selected_score": competition_result.selected_score,
                            "reason": competition_result.reason,
                        },
                    )
                )

            if selected_result is not None:
                eval_result = self._result_to_evaluation(selected_result)
                if selected_result.quality_score >= best_score:
                    best_answer = selected_result.answer
                    best_score = selected_result.quality_score
                    best_level = selected_result.level
            else:
                eval_result = EvaluationResult(
                    faithfulness=0.0,
                    completeness=0.0,
                    issues=["missing relevant results"],
                    suggestions=["尝试重写问题或升级检索策略"],
                )

            ctx.add_step(
                Step(
                    type="EVAL",
                    input={
                        "attempt": attempt,
                        "level": f"L{current_level.value}",
                        "query": current_query,
                    },
                    output={
                        "faithfulness": eval_result.faithfulness,
                        "completeness": eval_result.completeness,
                        "overall": eval_result.overall,
                        "issues": eval_result.issues,
                        "suggestions": eval_result.suggestions,
                    },
                )
            )
            ctx.add_issues(eval_result.issues)

            action_plan = ActionPlanner.from_issues(eval_result.issues)
            decision = self._policy.decide(
                ctx=ctx,
                eval_result=eval_result,
                action_plan=action_plan,
                retries_on_level=retries_on_level[current_level],
                total_retries=total_retries,
            )

            ctx.add_step(
                Step(
                    type="DECIDE",
                    input={
                        "attempt": attempt,
                        "quality_score": eval_result.overall,
                        "remaining_budget": self._policy.remaining_budget,
                    },
                    output={
                        "action": decision.action,
                        "reason": decision.reason,
                        "next_level": f"L{decision.strategy.value}",
                        "rewrite_hint": action_plan.rewrite_hint,
                    },
                )
            )

            metrics.rounds.append(
                RoundMetrics(
                    attempt=attempt,
                    query=current_query,
                    level=current_level,
                    strategies=[f"L{s.value}" for s in plan.strategies],
                    decomposed_queries=len(decomposed_queries),
                    expanded_queries=len(expanded_queries),
                    results=len(results),
                    valid_results=len(
                        [result for result in results if result.answer and result.quality_score > 0]
                    ),
                    selected_score=selected_result.quality_score if selected_result else 0.0,
                    round_cost=round_cost,
                    round_latency_ms=max((r.latency_ms for r in results), default=0.0),
                    decision=decision.action,
                    reason=decision.reason,
                )
            )
            metrics.total_attempts = attempt
            metrics.total_cost = self._policy.spent_budget
            metrics.total_latency_ms = sum(item.round_latency_ms for item in metrics.rounds)
            metrics.remaining_budget = self._policy.remaining_budget
            if attempt == 1 and decision.action == "stop":
                metrics.first_round_hit = True
            metrics.no_results = best_score <= 0.0
            self._emit_round_completed(metrics.rounds[-1], metrics.remaining_budget, trace_id)

            if decision.action == "stop":
                terminated_reason = decision.reason
                final_query = current_query
                break

            if decision.action == "rewrite":
                rewritten_query = self._rewriter.rewrite(
                    current_query,
                    action_plan.rewrite_hint,
                )
                ctx.add_step(
                    Step(
                        type="REWRITE",
                        input={"query": current_query, "hint": action_plan.rewrite_hint},
                        output={"rewritten_query": rewritten_query},
                    )
                )
                current_query = rewritten_query or current_query
                final_query = current_query
                retries_on_level[current_level] += 1
                total_retries += 1
                metrics.rewrite_count += 1
                continue

            if decision.action == "upgrade":
                previous_level = current_level
                current_level = decision.strategy
                final_query = current_query
                ctx.add_step(
                    Step(
                        type="UPGRADE",
                        input={"from": f"L{previous_level.value}"},
                        output={"to": f"L{current_level.value}"},
                    )
                )
                total_retries += 1
                metrics.upgrade_count += 1
                continue

            retries_on_level[current_level] += 1
            total_retries += 1
            metrics.retry_count += 1
            ctx.add_step(
                Step(
                    type="RETRY",
                    input={
                        "query": current_query,
                        "level": f"L{current_level.value}",
                    },
                    output={"retry_index": retries_on_level[current_level]},
                )
            )
            final_query = current_query

        if best_score > 0 and best_answer:
            self._memory.store(query, best_answer, best_score, best_level)

        metrics.no_results = best_score <= 0.0
        self._finalize_usage_metrics(metrics)
        metrics.components = {
            "rewriter": self._diff_stats(
                start_rewriter_stats,
                self._get_component_stats(self._rewriter),
            ),
            "search_engine": self._diff_stats(
                start_engine_stats,
                self._get_component_stats(self._engine),
            ),
        }
        metrics.remaining_budget = self._policy.remaining_budget
        self._emit_query_completed(
            metrics=metrics,
            query=query,
            final_query=final_query,
            level=best_level,
            terminated_reason=terminated_reason,
            quality_score=best_score,
        )

        # Emit all steps as individual events for detailed tracing
        self._emit_steps(ctx.steps, trace_id, metrics.rounds)

        return QueryResponse(
            answer=best_answer,
            quality_score=best_score,
            level=best_level,
            issues=ctx.issues,
            steps=ctx.steps,
            terminated_reason=terminated_reason,
            from_cache=False,
            metrics=metrics,
        )

    def _determine_round_budget(
        self,
        plan_budget,
        remaining_budget: float,
        attempt: int,
    ) -> float:
        """Determine how much budget the current round may spend."""
        if attempt == 1:
            initial_budget = plan_budget.total_budget - plan_budget.retry_budget
            requested = initial_budget if initial_budget > 0 else plan_budget.total_budget
        else:
            requested = plan_budget.retry_budget

        result = min(max(requested, 0.0), max(remaining_budget, 0.0))
        return cast(float, result)

    def _prepare_decomposed_queries(
        self,
        query: str,
        level: QueryLevel,
    ) -> list[str]:
        """Decompose non-trivial queries into sub-questions when useful."""
        if level == QueryLevel.L1:
            return [query]

        decomposed = self._rewriter.decompose(query)
        return decomposed if decomposed else [query]

    def _prepare_round_queries(
        self,
        query: str,
        level: QueryLevel,
        decomposed_queries: list[str],
    ) -> list[str]:
        """Build the bounded query set for the current round."""
        expanded = self._rewriter.expand(query)
        limit_by_level = {
            QueryLevel.L1: 3,
            QueryLevel.L2: 4,
            QueryLevel.L3: 6,
        }
        limit = limit_by_level.get(level, 4)

        ordered_queries: list[str] = []
        seen = set()
        for candidate in [query] + decomposed_queries + expanded:
            clean = " ".join(candidate.split()).strip()
            if not clean:
                continue
            normalized = clean.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            ordered_queries.append(clean)
            if len(ordered_queries) >= limit:
                break

        return ordered_queries if ordered_queries else [query]

    def _emit_round_completed(
        self,
        round_metrics: RoundMetrics,
        remaining_budget: float,
        trace_id: str,
    ) -> None:
        """Emit round telemetry when a collector is configured."""
        if self._collector is None:
            return

        self._collector.emit(
            RoundCompletedEvent(
                trace_id=trace_id,
                attempt=round_metrics.attempt,
                query=round_metrics.query,
                level=f"L{round_metrics.level.value}",
                strategies=list(round_metrics.strategies),
                decomposed_queries=round_metrics.decomposed_queries,
                expanded_queries=round_metrics.expanded_queries,
                results=round_metrics.results,
                valid_results=round_metrics.valid_results,
                selected_score=round_metrics.selected_score,
                round_cost=round_metrics.round_cost,
                round_latency_ms=round_metrics.round_latency_ms,
                decision=round_metrics.decision,
                reason=round_metrics.reason,
                remaining_budget=remaining_budget,
            )
        )

    def _emit_query_completed(
        self,
        *,
        metrics: QueryMetrics,
        query: str,
        final_query: str,
        level: QueryLevel,
        terminated_reason: str,
        quality_score: float,
    ) -> None:
        """Emit final query telemetry when a collector is configured."""
        if self._collector is None:
            return

        self._collector.emit(
            QueryCompletedEvent(
                trace_id=metrics.trace_id,
                query=query,
                final_query=final_query,
                cache_hit=metrics.cache_hit,
                total_attempts=metrics.total_attempts,
                rewrite_count=metrics.rewrite_count,
                upgrade_count=metrics.upgrade_count,
                retry_count=metrics.retry_count,
                final_level=f"L{level.value}",
                terminated_reason=terminated_reason,
                quality_score=quality_score,
                total_latency_ms=metrics.total_latency_ms,
                estimated_cost=metrics.total_cost,
                llm_cost=metrics.llm_cost,
                prompt_tokens=metrics.prompt_tokens,
                completion_tokens=metrics.completion_tokens,
                total_tokens=metrics.total_tokens,
                first_round_hit=metrics.first_round_hit,
                no_results=metrics.no_results,
            )
        )

    def _emit_steps(
        self,
        steps: list[Step],
        trace_id: str,
        rounds: list[RoundMetrics],
    ) -> None:
        """Emit each execution step as an individual event for detailed tracing."""
        if self._collector is None:
            return

        # Map rounds by attempt for looking up round-level context
        # Note: kept for future use when accessing round-level context
        _rounds_by_attempt = {r.attempt: r for r in rounds}

        for step in steps:
            # Get attempt from input if available
            attempt = step.input.get("attempt", 1)
            level_str = step.level.value if step.level else "L1"
            level = str(level_str) if isinstance(level_str, int) else level_str

            self._collector.emit(
                StepEvent(
                    trace_id=trace_id,
                    step_type=step.type,
                    attempt=attempt,
                    level=level,
                    input_data=step.input,
                    output_data=step.output,
                    latency_ms=step.latency_ms,
                )
            )

    def _finalize_usage_metrics(self, metrics: QueryMetrics) -> None:
        """Populate query-level token and LLM cost metrics from the collector."""
        if self._collector is None:
            return

        usage = self._collector.trace_usage(metrics.trace_id)
        metrics.prompt_tokens = usage.prompt_tokens
        metrics.completion_tokens = usage.completion_tokens
        metrics.total_tokens = usage.total_tokens
        metrics.llm_cost = usage.estimated_cost

    def _match_selected_result(
        self,
        results: list[SearchResult],
        competition: CompetitionResult,
    ) -> Optional[SearchResult]:
        """Locate the full selected result returned by the answer selector."""
        for result in results:
            if (
                result.level == competition.selected_level
                and result.query == competition.selected_query
                and result.answer == competition.selected_answer
            ):
                return result
        return None

    def _result_to_evaluation(self, result: SearchResult) -> EvaluationResult:
        """Convert a selected search result back into an evaluation object."""
        return EvaluationResult(
            faithfulness=result.faithfulness,
            completeness=result.completeness,
            issues=list(result.issues),
            suggestions=list(result.suggestions),
        )

    def _get_component_stats(self, component: Any) -> Dict[str, Any]:
        """Get a component stats snapshot when the component supports it."""
        if hasattr(component, "stats_snapshot"):
            return cast(Dict[str, Any], getattr(component, "stats_snapshot")())
        return {}

    def _diff_stats(
        self,
        before: Dict[str, Any],
        after: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Subtract nested numeric stats snapshots to get per-query deltas."""
        keys = set(before) | set(after)
        diff: Dict[str, Any] = {}

        for key in keys:
            before_value = before.get(key, 0)
            after_value = after.get(key, 0)

            if isinstance(before_value, dict) or isinstance(after_value, dict):
                nested_before = before_value if isinstance(before_value, dict) else {}
                nested_after = after_value if isinstance(after_value, dict) else {}
                diff[key] = self._diff_stats(nested_before, nested_after)
                continue

            if isinstance(before_value, (int, float)) and isinstance(after_value, (int, float)):
                diff[key] = float(after_value - before_value)

        return diff
