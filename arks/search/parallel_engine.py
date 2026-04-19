"""Parallel search engine for concurrent multi-path search."""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from arks.domain.cost import CostTracker
from arks.domain.query import QueryLevel
from arks.executor.base import ExecutionResult
from arks.index.node import Node
from arks.executor.l1_strategy import L1VectorStrategy
from arks.executor.l2_strategy import L2TreeWalkStrategy
from arks.executor.l3_strategy import L3MultiPathStrategy
from arks.evaluator.quality_evaluator import QualityEvaluator
from arks.observability import MetricsCollector, SearchPathEvent
from arks.policy.budget_allocator import BudgetAllocation, BudgetAllocator
from arks.retrieval.hybrid_retriever import HybridRetriever
from arks.utils.tracing import clear_trace_id, create_logger, set_trace_id


@dataclass
class SearchPath:
    """A single search path."""

    level: QueryLevel
    query: str
    budget: float
    status: str = "pending"  # pending, running, completed, failed


@dataclass
class SearchResult:
    """Result from a single search path execution."""

    level: QueryLevel
    query: str
    answer: str
    quality_score: float
    latency_ms: float
    cost: float
    faithfulness: float = 0.0
    completeness: float = 0.0
    issues: List[str] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)
    contexts: List[str] = field(default_factory=list)
    source_ids: List[str] = field(default_factory=list)
    source_files: List[str] = field(default_factory=list)


class StopContext:
    """Shared state for cooperative cancellation of search paths."""

    def __init__(self):
        self.should_stop: bool = False


class BudgetContext:
    """Shared budget state for all concurrent search paths in one round."""

    def __init__(self, total_budget: float):
        self.total_budget = max(total_budget, 0.0)
        self.spent = 0.0
        self.reserved = 0.0
        self._lock = asyncio.Lock()

    async def try_reserve(self, amount: float) -> bool:
        """Reserve path budget before a search path starts."""
        if amount <= 0 or self.total_budget <= 0:
            return False

        async with self._lock:
            remaining = self.total_budget - self.spent - self.reserved
            if remaining + 1e-12 < amount:
                return False
            self.reserved += amount
            return True

    async def finalize(self, reserved: float, actual_cost: float) -> None:
        """Release the reserved amount and record actual cost."""
        async with self._lock:
            self.reserved = max(0.0, self.reserved - max(reserved, 0.0))
            self.spent += max(actual_cost, 0.0)


class ParallelSearchEngine:
    """
    Parallel multi-path search engine.

    Executes multiple search paths concurrently using asyncio.
    Supports early stopping when quality threshold is met.
    Uses cooperative cancellation via StopContext instead of task.cancel().
    """

    def __init__(
        self,
        hybrid_retriever: HybridRetriever,
        l1_strategy: L1VectorStrategy,
        l2_strategy: L2TreeWalkStrategy,
        l3_strategy: L3MultiPathStrategy,
        evaluator: QualityEvaluator,
        budget_allocator: BudgetAllocator,
        cost_tracker: Optional[CostTracker] = None,
        max_concurrent: int = 3,
        quality_threshold: float = 0.85,
        min_results_before_stop: int = 2,
        cost_ratio_threshold: float = 0.8,
        collector: Optional[MetricsCollector] = None,
    ):
        self._retriever = hybrid_retriever
        self._strategies: Dict[QueryLevel, Any] = {
            QueryLevel.L1: l1_strategy,
            QueryLevel.L2: l2_strategy,
            QueryLevel.L3: l3_strategy,
        }
        self._evaluator = evaluator
        self._budget_allocator = budget_allocator
        self._cost_tracker = cost_tracker or CostTracker()
        self._max_concurrent = max_concurrent
        self._quality_threshold = quality_threshold
        self._min_results_before_stop = min_results_before_stop
        self._cost_ratio_threshold = cost_ratio_threshold
        self._collector = collector
        self._logger = create_logger("ParallelEngine")
        self._stats: Dict[str, float] = {
            "search_requests": 0,
            "retrieval_queries": 0,
            "retrieval_shared_paths": 0,
            "completed_paths": 0,
            "failed_paths": 0,
            "budget_rejections": 0,
            "early_stops": 0,
        }

    async def search(
        self,
        query: str,
        expanded_queries: List[str],
        strategy_levels: List[QueryLevel],
        trace_id: str = "",
        total_budget: Optional[float] = None,
        budget_allocation: Optional[BudgetAllocation] = None,
    ) -> List[SearchResult]:
        """
        Execute parallel multi-path search.

        Args:
            query: Original user query
            expanded_queries: Expanded queries for different angles
            strategy_levels: Strategy levels to use
            trace_id: Trace ID for correlating logs across shards
            total_budget: Maximum budget this round can consume
            budget_allocation: Per-level budget distribution

        Returns:
            List of SearchResults from all paths
        """
        self._stats["search_requests"] += 1
        spendable_budget = max(
            total_budget if total_budget is not None else self._budget_allocator._default_budget,
            0.0,
        )
        paths = self._build_paths(
            expanded_queries=expanded_queries,
            strategy_levels=strategy_levels,
            total_budget=spendable_budget,
            budget_allocation=budget_allocation,
        )

        self._logger.debug(
            f"Starting {len(paths)} search paths",
            trace_id=trace_id,
            num_paths=len(paths),
            max_concurrent=self._max_concurrent,
            total_budget=round(spendable_budget, 6),
            query=query[:50],
        )

        if not paths or spendable_budget <= 0:
            return []

        # Phase 1: Multi-query retrieval with fusion
        # Each expanded query does independent retrieval, then results are fused
        unique_queries = list(dict.fromkeys(expanded_queries))
        self._stats["retrieval_queries"] += len(unique_queries)

        fused_retrieval: Optional[List[Node]] = None
        has_multi_query = hasattr(self._retriever, "multi_query_retrieve")
        if unique_queries and has_multi_query:
            try:
                # Use multi-query fusion to get diverse results from all expanded queries
                fused_retrieval = await asyncio.to_thread(
                    self._retriever.multi_query_retrieve,
                    unique_queries,
                    top_k=10,
                )
                # With fusion, all paths share the same results
                self._stats["retrieval_shared_paths"] += len(paths)
            except Exception as e:
                # Fallback to per-query shared retrieval
                fused_retrieval = None
                self._logger.debug(f"Multi-query fusion failed: {e}")

        # Build shared retrieval tasks for fallback mode
        shared_retrieval_tasks: Dict[str, asyncio.Task] = {}
        if fused_retrieval is None:
            # Original behavior: one task per unique query, shared across paths
            shared_retrieval_tasks = {
                query: asyncio.create_task(self._retrieve_once(query, trace_id))
                for query in unique_queries
            }
            self._stats["retrieval_shared_paths"] += max(len(paths) - len(unique_queries), 0)

        stop_ctx = StopContext()
        budget_ctx = BudgetContext(spendable_budget)
        semaphore = asyncio.Semaphore(self._max_concurrent)

        # Phase 2: Run strategy paths
        tasks = []
        for path in paths:
            if fused_retrieval is not None:
                # All paths share the fused retrieval results
                async def fused_retrieve_task():
                    return fused_retrieval

                retrieve_task = asyncio.create_task(fused_retrieve_task())
            else:
                # Paths share retrieval tasks per unique query
                retrieve_task = shared_retrieval_tasks.get(path.query)  # type: ignore[assignment]

            tasks.append(
                asyncio.create_task(
                    self._run_path(
                        path,
                        semaphore,
                        trace_id,
                        stop_ctx,
                        budget_ctx,
                        retrieve_task=retrieve_task,
                    )
                )
            )

        results: List[SearchResult] = []
        try:
            for task in asyncio.as_completed(tasks):
                try:
                    result = await task
                    if result is None:
                        continue

                    results.append(result)
                    self._logger.debug(
                        "Path completed",
                        trace_id=trace_id,
                        level=f"L{result.level.value}",
                        quality=result.quality_score,
                        latency_ms=round(result.latency_ms, 2),
                        spent_budget=round(budget_ctx.spent, 6),
                    )

                    if not stop_ctx.should_stop and self._should_early_stop(
                        results, spendable_budget
                    ):
                        self._logger.info(
                            "Early stopping triggered",
                            trace_id=trace_id,
                            num_completed=len(results),
                        )
                        self._stats["early_stops"] += 1
                        stop_ctx.should_stop = True

                except asyncio.CancelledError:
                    continue
        finally:
            await asyncio.gather(*tasks, return_exceptions=True)

        return results

    def _build_paths(
        self,
        expanded_queries: List[str],
        strategy_levels: List[QueryLevel],
        total_budget: float,
        budget_allocation: Optional[BudgetAllocation],
    ) -> List[SearchPath]:
        """Build budget-aware search paths for this round."""
        if not expanded_queries or not strategy_levels:
            return []

        query_count = len(expanded_queries)
        level_counts: Dict[QueryLevel, int] = {}
        for level in strategy_levels:
            level_counts[level] = level_counts.get(level, 0) + query_count

        paths: List[SearchPath] = []
        for q in expanded_queries:
            for level in strategy_levels:
                if budget_allocation is not None:
                    level_budget = total_budget * budget_allocation.per_path.get(level, 0.0)
                else:
                    level_budget = total_budget / max(len(strategy_levels), 1)

                per_path_budget = level_budget / max(level_counts.get(level, 1), 1)
                paths.append(SearchPath(level=level, query=q, budget=per_path_budget))

        return paths

    def _build_retrieval_tasks(
        self,
        expanded_queries: List[str],
        trace_id: str,
    ) -> Dict[str, "asyncio.Task[List[Node]]"]:
        """Create one shared retrieval task per unique query."""
        unique_queries = list(dict.fromkeys(expanded_queries))
        return {
            query: asyncio.create_task(self._retrieve_once(query, trace_id))
            for query in unique_queries
        }

    async def _retrieve_once(
        self,
        query: str,
        trace_id: str,
    ) -> List[Node]:
        """Retrieve nodes once and share the result across strategy paths."""
        set_trace_id(trace_id)
        try:
            return await asyncio.to_thread(self._retriever.retrieve, query, 10)
        finally:
            clear_trace_id()

    async def _run_path(
        self,
        path: SearchPath,
        semaphore: asyncio.Semaphore,
        trace_id: str,
        stop_ctx: StopContext,
        budget_ctx: BudgetContext,
        retrieve_task: "asyncio.Task[List[Node]]",
    ) -> Optional[SearchResult]:
        """Run a single search path with cooperative cancellation."""
        set_trace_id(trace_id)

        reserved_budget = 0.0
        finalized_budget = False

        async with semaphore:
            if stop_ctx.should_stop:
                result = SearchResult(
                    level=path.level,
                    query=path.query,
                    answer="",
                    quality_score=0.0,
                    latency_ms=0,
                    cost=0,
                    issues=["stopped_early"],
                    contexts=[],
                )
                self._emit_path_event(
                    trace_id=trace_id,
                    result=result,
                    status="stopped_early",
                    reserved_budget=reserved_budget,
                    retrieved_count=0,
                )
                return result

            if not await budget_ctx.try_reserve(path.budget):
                self._stats["budget_rejections"] += 1
                result = SearchResult(
                    level=path.level,
                    query=path.query,
                    answer="",
                    quality_score=0.0,
                    latency_ms=0,
                    cost=0,
                    issues=["budget_exhausted"],
                    contexts=[],
                )
                self._emit_path_event(
                    trace_id=trace_id,
                    result=result,
                    status="budget_rejected",
                    reserved_budget=path.budget,
                    retrieved_count=0,
                )
                return result
            reserved_budget = path.budget

            path.status = "running"
            start_time = time.time()
            shard_logger = create_logger(f"Shard-L{path.level.value}")

            shard_logger.debug(
                "Path started",
                trace_id=trace_id,
                level=f"L{path.level.value}",
                query=path.query[:50],
                reserved_budget=round(path.budget, 6),
            )

            try:
                retrieved = list(await retrieve_task)

                if stop_ctx.should_stop:
                    result = SearchResult(
                        level=path.level,
                        query=path.query,
                        answer="",
                        quality_score=0.0,
                        latency_ms=0,
                        cost=0,
                        issues=["stopped_early"],
                        contexts=[],
                    )
                    self._emit_path_event(
                        trace_id=trace_id,
                        result=result,
                        status="stopped_early",
                        reserved_budget=reserved_budget,
                        retrieved_count=len(retrieved),
                    )
                    return result

                shard_logger.debug(
                    "Retrieval done", trace_id=trace_id, num_retrieved=len(retrieved)
                )

                strategy = self._strategies.get(path.level)
                if strategy:
                    exec_result = strategy.execute(path.query, retrieved)
                else:
                    exec_result = ExecutionResult(
                        answer="No strategy found", contexts=[], level_used=path.level
                    )

                shard_logger.debug(
                    "Strategy executed",
                    trace_id=trace_id,
                    level=f"L{path.level.value}",
                    context_count=len(exec_result.contexts),
                )

                eval_result = self._evaluator.evaluate(
                    path.query, exec_result.answer, exec_result.contexts
                )

                elapsed = time.time() - start_time
                cost = self._calculate_cost(path.level, exec_result, elapsed)
                self._cost_tracker.total += cost
                await budget_ctx.finalize(reserved_budget, cost)
                finalized_budget = True

                if budget_ctx.spent >= budget_ctx.total_budget:
                    stop_ctx.should_stop = True

                path.status = "completed"
                self._stats["completed_paths"] += 1
                shard_logger.info(
                    "Path completed",
                    trace_id=trace_id,
                    level=f"L{path.level.value}",
                    quality_score=round(eval_result.overall, 3),
                    latency_ms=round(elapsed * 1000, 2),
                    actual_cost=round(cost, 6),
                )

                issues = list(eval_result.issues)
                if cost > path.budget + 1e-12:
                    issues.append("budget_overrun")

                result = SearchResult(
                    level=path.level,
                    query=path.query,
                    answer=exec_result.answer,
                    quality_score=eval_result.overall,
                    latency_ms=elapsed * 1000,
                    cost=cost,
                    faithfulness=eval_result.faithfulness,
                    completeness=eval_result.completeness,
                    issues=issues,
                    suggestions=list(eval_result.suggestions),
                    contexts=exec_result.contexts,
                    source_ids=self._extract_source_ids(exec_result),
                    source_files=self._extract_source_files(exec_result),
                )
                self._emit_path_event(
                    trace_id=trace_id,
                    result=result,
                    status="completed",
                    reserved_budget=reserved_budget,
                    retrieved_count=len(retrieved),
                )
                return result

            except asyncio.CancelledError:
                path.status = "failed"
                self._stats["failed_paths"] += 1
                shard_logger.warning(
                    "Path cancelled", trace_id=trace_id, level=f"L{path.level.value}"
                )
                result = SearchResult(
                    level=path.level,
                    query=path.query,
                    answer="",
                    quality_score=0.0,
                    latency_ms=0,
                    cost=0,
                    issues=["cancelled"],
                    contexts=[],
                )
                self._emit_path_event(
                    trace_id=trace_id,
                    result=result,
                    status="cancelled",
                    reserved_budget=reserved_budget,
                    retrieved_count=0,
                )
                return result

            except Exception as e:
                path.status = "failed"
                self._stats["failed_paths"] += 1
                shard_logger.error(
                    "Path failed", trace_id=trace_id, level=f"L{path.level.value}", error=str(e)
                )
                result = SearchResult(
                    level=path.level,
                    query=path.query,
                    answer="",
                    quality_score=0.0,
                    latency_ms=0,
                    cost=0,
                    issues=[str(e)],
                    contexts=[],
                )
                self._emit_path_event(
                    trace_id=trace_id,
                    result=result,
                    status="failed",
                    reserved_budget=reserved_budget,
                    retrieved_count=0,
                )
                return result
            finally:
                if reserved_budget > 0 and not finalized_budget:
                    await budget_ctx.finalize(reserved_budget, 0.0)
                clear_trace_id()

    def _should_early_stop(
        self,
        results: List[SearchResult],
        budget_limit: float,
    ) -> bool:
        """Check if should stop early based on configurable policy."""
        valid_results = [r for r in results if r.answer and r.quality_score > 0]
        if len(valid_results) < self._min_results_before_stop:
            return False

        high_quality = [r for r in valid_results if r.quality_score >= self._quality_threshold]
        if high_quality:
            return True

        total_cost = sum(r.cost for r in results)
        if budget_limit > 0 and total_cost / budget_limit >= self._cost_ratio_threshold:
            return True

        return False

    def _calculate_cost(
        self, level: QueryLevel, exec_result: ExecutionResult, elapsed: float
    ) -> float:
        """
        Calculate actual cost using token-based model.

        Uses tokens_used from ExecutionResult if available,
        otherwise falls back to time-based estimate.
        """
        if exec_result.tokens_used > 0:
            tokens_in = exec_result.tokens_used // 2
            tokens_out = exec_result.tokens_used - tokens_in
            return tokens_in * 0.27 / 1_000_000 + tokens_out * 1.10 / 1_000_000

        cost_per_second = {
            QueryLevel.L1: 0.0001,
            QueryLevel.L2: 0.0003,
            QueryLevel.L3: 0.0005,
        }
        return cost_per_second.get(level, 0.0002) * elapsed

    def stats_snapshot(self) -> Dict[str, object]:
        """Return cumulative search engine stats for observability."""
        snapshot: Dict[str, object] = dict(self._stats)
        if hasattr(self._retriever, "stats_snapshot"):
            snapshot["retriever"] = self._retriever.stats_snapshot()
        return snapshot

    def _emit_path_event(
        self,
        *,
        trace_id: str,
        result: SearchResult,
        status: str,
        reserved_budget: float,
        retrieved_count: int,
    ) -> None:
        """Emit path-level telemetry when a collector is configured."""
        if self._collector is None:
            return

        self._collector.emit(
            SearchPathEvent(
                trace_id=trace_id,
                query=result.query,
                level=f"L{result.level.value}",
                status=status,
                reserved_budget=reserved_budget,
                actual_cost=result.cost,
                quality_score=result.quality_score,
                latency_ms=result.latency_ms,
                retrieved_count=retrieved_count,
                issues=list(result.issues),
            )
        )

    def _extract_source_ids(self, exec_result: ExecutionResult) -> List[str]:
        """Extract unique node ids used as evidence for a search result."""
        seen = set()
        source_ids: List[str] = []
        for node in exec_result.nodes:
            if node.id in seen:
                continue
            seen.add(node.id)
            source_ids.append(node.id)
        return source_ids

    def _extract_source_files(self, exec_result: ExecutionResult) -> List[str]:
        """Extract unique source file identifiers for evidence tracking."""
        seen = set()
        source_files: List[str] = []
        for node in exec_result.nodes:
            candidate = node.source_file or str(node.metadata.get("source") or "")
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            source_files.append(candidate)
        return source_files
