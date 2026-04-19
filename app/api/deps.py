"""Dependency injection for ARKS API."""

import logging
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from arks.config import load_config, ARKSConfig
from arks.control.loop import MainLoop
from arks.domain.cost import CostTracker
from arks.evaluator.quality_evaluator import QualityEvaluator
from arks.executor.l1_strategy import L1VectorStrategy
from arks.executor.l2_strategy import L2TreeWalkStrategy
from arks.executor.l3_strategy import L3MultiPathStrategy
from arks.memory import Memory
from arks.models.deepseek_r1 import DeepSeekR1Evaluator
from arks.models.deepseek_v3 import DeepSeekV3Executor
from arks.models.qwen import QwenRouterClient
from arks.observability import MetricsCollector, JSONLMetricsSink, InMemoryMetricsSink
from arks.policy.budget_allocator import BudgetAllocator
from arks.policy.engine import PolicyEngine
from arks.policy.strategy_planner import StrategyPlanner
from arks.retrieval.hybrid_retriever import HybridRetriever
from arks.retrieval.query_rewriter import QueryRewriter
from arks.search.answer_selector import AnswerSelector
from arks.search.parallel_engine import ParallelSearchEngine
from arks.utils.tracing import configure_logging

from app.services.index_manager import IndexManager, get_index_manager

logger = logging.getLogger(__name__)


def get_arks_config() -> ARKSConfig:
    """Load ARKS configuration from config.yaml."""
    config = load_config()
    logger = logging.getLogger(__name__)
    logger.debug(
        f"Config loaded - max_budget: {config.execution.max_budget}, l2_max_depth: {config.execution.l2_max_depth}"
    )
    return config


@lru_cache()
def get_index_store() -> IndexManager:
    """Get the index store (IndexManager)."""
    return get_index_manager()


# --- LLM Clients ---


def get_router_client() -> QwenRouterClient:
    """Get the router LLM client (Qwen)."""
    config = get_arks_config()
    client = QwenRouterClient(config=config.router_model)
    logger.debug(f"[INIT] Router client with model: {config.router_model.model_name}")
    return client


def get_executor_client() -> DeepSeekV3Executor:
    """Get the executor LLM client (DeepSeek Chat)."""
    config = get_arks_config()
    client = DeepSeekV3Executor(config=config.executor_model)
    logger.debug(f"[INIT] Executor client with model: {config.executor_model.model_name}")
    return client


def get_evaluator_client() -> DeepSeekR1Evaluator:
    """Get the evaluator LLM client (DeepSeek R1)."""
    config = get_arks_config()
    client = DeepSeekR1Evaluator(config=config.evaluator_model)
    logger.debug(f"[INIT] Evaluator client with model: {config.evaluator_model.model_name}")
    return client


# --- Core Components ---


@lru_cache()
def get_query_rewriter() -> QueryRewriter:
    """Get the query rewriter."""
    return QueryRewriter(llm_client=get_router_client())


def get_strategy_planner() -> StrategyPlanner:
    """Get the strategy planner."""
    return StrategyPlanner(router_client=get_router_client())


def get_budget_allocator() -> BudgetAllocator:
    """Get the budget allocator."""
    config = get_arks_config()
    return BudgetAllocator(default_budget=config.execution.max_budget)


def get_policy_engine() -> PolicyEngine:
    """Get the policy engine."""
    config = get_arks_config()
    return PolicyEngine(
        strategy_planner=get_strategy_planner(),
        budget_allocator=get_budget_allocator(),
        max_budget=config.execution.max_budget,
        max_concurrent=config.execution.max_concurrent,
        max_retries_per_level=config.execution.max_retries_per_level,
        max_total_retries=config.execution.max_total_retries,
    )


@lru_cache()
def get_hybrid_retriever() -> HybridRetriever:
    """Get the hybrid retriever."""
    index_store = get_index_store()
    return HybridRetriever(
        index_store=index_store._store,  # Access the underlying IndexStore
        alpha=0.5,
        rrf_k=50,
    )


@lru_cache()
def get_quality_evaluator() -> QualityEvaluator:
    """Get the quality evaluator."""
    return QualityEvaluator(evaluator_client=get_evaluator_client())


def get_l1_strategy() -> L1VectorStrategy:
    """Get L1 vector search strategy."""
    return L1VectorStrategy(
        executor_client=get_executor_client(),
        top_k=5,
    )


def get_l2_strategy() -> L2TreeWalkStrategy:
    """Get L2 tree walk strategy."""
    config = get_arks_config()
    logger.debug(f"[L2STRATEGY] Initializing with max_depth={config.execution.l2_max_depth}")
    return L2TreeWalkStrategy(
        index_store=get_index_store()._store,
        executor_client=get_executor_client(),
        max_depth=config.execution.l2_max_depth,
    )


def get_l3_strategy() -> L3MultiPathStrategy:
    """Get L3 multi-path search strategy."""
    return L3MultiPathStrategy(
        index_store=get_index_store()._store,
        executor_client=get_executor_client(),
        hybrid_retriever=get_hybrid_retriever(),
        beam_width=3,
    )


def get_parallel_engine() -> ParallelSearchEngine:
    """Get the parallel search engine."""
    config = get_arks_config()
    return ParallelSearchEngine(
        hybrid_retriever=get_hybrid_retriever(),
        l1_strategy=get_l1_strategy(),
        l2_strategy=get_l2_strategy(),
        l3_strategy=get_l3_strategy(),
        evaluator=get_quality_evaluator(),
        budget_allocator=get_budget_allocator(),
        cost_tracker=CostTracker(),
        max_concurrent=config.execution.max_concurrent,
        quality_threshold=config.execution.quality_threshold,
    )


@lru_cache()
def get_answer_selector() -> AnswerSelector:
    """Get the answer selector."""
    return AnswerSelector(llm_client=get_router_client())


@lru_cache()
def get_memory() -> Memory:
    """Get the memory instance."""
    return Memory()


# --- Metrics Collector ---


@lru_cache()
def get_metrics_collector() -> MetricsCollector:
    """Create a metrics collector with JSONL and in-memory sinks."""
    # Create logs directory with timestamp
    output_dir = Path("logs")
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_dir = output_dir / f"api_session_{timestamp}"
    session_dir.mkdir(parents=True, exist_ok=True)

    metrics_file = session_dir / "metrics.jsonl"
    json_sink = JSONLMetricsSink(str(metrics_file))
    memory_sink = InMemoryMetricsSink()

    collector = MetricsCollector(sinks=[json_sink, memory_sink])

    logger.info(f"[METRICS] Enabled - file: {metrics_file}")

    return collector


# --- Database (stub for future use) ---


def get_db():
    """Database dependency stub. Currently a no-op since ARKS uses file-based storage."""
    return None


# --- MainLoop ---

# Configure structured logging at module load
configure_logging(level="DEBUG")
logger.info("[LOGGING] Structured logging enabled at DEBUG level")


@lru_cache()
def get_main_loop() -> MainLoop:
    """Get the configured ARKS MainLoop instance."""
    return MainLoop(
        query_rewriter=get_query_rewriter(),
        policy_engine=get_policy_engine(),
        parallel_engine=get_parallel_engine(),
        answer_selector=get_answer_selector(),
        memory=get_memory(),
        collector=get_metrics_collector(),
    )
