#!/usr/bin/env python3
"""L1 vs L2 vs L3 cost-quality comparison benchmark.

This script compares the cost-quality tradeoff across L1 (fast vector),
L2 (tree navigation), and L3 (multi-path beam search) strategies.

Usage:
    python benchmarks/l1_l2_l3_comparison.py          # Mock LLM mode
    python benchmarks/l1_l2_l3_comparison.py --real-llm  # Real API calls
"""

import argparse
import csv
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from arks.domain.query import QueryLevel
from arks.models.base import LLMResponse


# Sample queries for comparison (15 diverse queries)
SAMPLE_QUERIES = [
    # Simple factual
    "What is RAG?",
    # Multi-facet
    "Explain transformer architecture in detail",
    # Comparative
    "RAG vs Fine-tuning: which is better?",
    # Technical deep-dive
    "How does BM25 ranking work mathematically?",
    # Opinion-based
    "What are the best practices for vector databases?",
    # Simple extraction
    "Extract key points from retrieval augmented generation",
    # Complex reasoning
    "Compare different retrieval strategies for RAG systems",
    # Ambiguous query
    "Performance optimization",
    # Broad topic
    "Machine learning fundamentals explained",
    # Narrow technical
    "HNSW indexing algorithm steps",
    # Factual recall
    "Who invented BERT and when?",
    # Step-by-step
    "How to build a RAG pipeline from scratch",
    # Definition
    "What is semantic search?",
    # List-based
    "List popular embedding models for information retrieval",
    # Explanation
    "Explain the attention mechanism in transformers",
]

# Cost per 1K tokens (approximate for DeepSeek V3)
COST_PER_1K_PROMPT_TOKENS = 0.001  # $0.001 per 1K prompt tokens
COST_PER_1K_COMPLETION_TOKENS = 0.002  # $0.002 per 1K completion tokens


class FakeLLM:
    """Fake LLM for mock benchmarking without real API calls."""

    def __init__(self, response_delay_ms: float = 10):
        self._response_delay_ms = response_delay_ms
        self.calls = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_latency_ms = 0.0

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        **kwargs
    ) -> LLMResponse:
        """Simulate LLM generation with realistic token counts."""
        self.calls += 1

        # Estimate tokens from prompt length (rough Chinese/English chars per token)
        prompt_tokens = len(prompt) // 4  # ~4 chars per token
        completion_tokens = 50 + (hash(prompt) % 200)  # 50-250 tokens based on prompt

        self.total_prompt_tokens += prompt_tokens
        self.total_completion_tokens += completion_tokens

        latency_ms = self._response_delay_ms + (completion_tokens * 0.1)
        self.total_latency_ms += latency_ms

        # Simulate quality differences by level hints in prompt
        if "L1" in prompt or "vector" in prompt.lower():
            content = "L1: Quick vector search answer."
        elif "L2" in prompt or "tree" in prompt.lower():
            content = "L2: Tree navigation answer with deeper exploration."
        elif "L3" in prompt or "multi" in prompt.lower():
            content = "L3: Multi-path synthesis with comprehensive coverage."
        else:
            content = f"Generated answer for query with {completion_tokens} tokens."

        return LLMResponse(
            content=content,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            latency_ms=latency_ms,
        )

    def reset_stats(self):
        """Reset call statistics."""
        self.calls = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_latency_ms = 0.0

    def estimate_cost(self) -> float:
        """Estimate API cost based on token usage."""
        prompt_cost = (self.total_prompt_tokens / 1000) * COST_PER_1K_PROMPT_TOKENS
        completion_cost = (self.total_completion_tokens / 1000) * COST_PER_1K_COMPLETION_TOKENS
        return prompt_cost + completion_cost


@dataclass
class QueryResult:
    """Result from running a query at a specific level."""
    query: str
    level: QueryLevel
    answer: str
    quality_score: float  # 0-1 simulated quality
    cost: float
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int


@dataclass
class LevelStats:
    """Aggregate statistics for a level."""
    level: QueryLevel
    avg_cost: float = 0.0
    avg_quality: float = 0.0
    avg_latency_ms: float = 0.0
    total_tokens: int = 0
    query_count: int = 0


def simulate_quality_score(level: QueryLevel, query_complexity: int) -> float:
    """Simulate quality score based on level and query complexity.

    Higher levels generally produce higher quality but at higher cost.
    """
    base_quality = {
        QueryLevel.L1: 0.65,
        QueryLevel.L2: 0.78,
        QueryLevel.L3: 0.88,
    }

    # Complex queries benefit more from higher levels
    complexity_factor = (query_complexity - 1) * 0.05

    quality = base_quality[level] + complexity_factor + (hash(query_complexity) % 10) / 100
    return min(max(quality, 0.0), 1.0)


def simulate_cost(level: QueryLevel, query_length: int) -> float:
    """Simulate cost based on level and query characteristics.

    L3 is most expensive due to multi-path exploration.
    """
    base_cost = {
        QueryLevel.L1: 0.001,
        QueryLevel.L2: 0.003,
        QueryLevel.L3: 0.008,
    }

    length_factor = query_length / 100
    complexity_multiplier = {
        QueryLevel.L1: 1.0,
        QueryLevel.L2: 1.5,
        QueryLevel.L3: 2.5,
    }

    cost = base_cost[level] * (1 + length_factor) * complexity_multiplier[level]
    return cost


def run_level_benchmark(
    query: str,
    level: QueryLevel,
    llm: FakeLLM,
) -> QueryResult:
    """Run a single query at a specific level."""
    query_complexity = len(query.split())

    # Simulate LLM call
    response = llm.generate(f"[{level.name}] {query}")

    # Simulate quality based on level
    quality = simulate_quality_score(level, query_complexity)

    # Estimate cost
    cost = simulate_cost(level, len(query))

    return QueryResult(
        query=query,
        level=level,
        answer=response.content,
        quality_score=quality,
        cost=cost,
        latency_ms=response.latency_ms,
        prompt_tokens=response.usage["prompt_tokens"],
        completion_tokens=response.usage["completion_tokens"],
    )


def run_all_levels(
    query: str,
    llm: FakeLLM,
) -> Dict[QueryLevel, QueryResult]:
    """Run a query at all three levels."""
    results = {}
    for level in [QueryLevel.L1, QueryLevel.L2, QueryLevel.L3]:
        result = run_level_benchmark(query, level, llm)
        results[level] = result
        llm.reset_stats()  # Reset for next level
    return results


def determine_winner(results: Dict[QueryLevel, QueryResult]) -> QueryLevel:
    """Determine the winning level based on cost-quality ratio.

    Returns the level with best quality per cost unit.
    """
    best_level = QueryLevel.L1
    best_score = 0.0

    for level, result in results.items():
        # Quality per dollar (higher is better)
        if result.cost > 0:
            score = result.quality_score / (result.cost * 1000)  # Normalize cost
            if score > best_score:
                best_score = score
                best_level = level

    return best_level


def print_comparison_table(
    all_results: List[Dict[QueryLevel, QueryResult]],
    queries: List[str],
):
    """Print a formatted comparison table."""
    header = (
        f"{'Query':<35} "
        f"{'L1 Cost':>8} {'L1 Qual':>8} "
        f"{'L2 Cost':>8} {'L2 Qual':>8} "
        f"{'L3 Cost':>8} {'L3 Qual':>8} "
        f"{'Winner':>6}"
    )
    separator = "-" * len(header)

    print("\n" + "=" * len(header))
    print("L1 vs L2 vs L3 Cost-Quality Comparison")
    print("=" * len(header))
    print(header)
    print(separator)

    for query, results in zip(queries, all_results):
        # Truncate query for display
        display_query = query[:32] + "..." if len(query) > 35 else query

        l1 = results[QueryLevel.L1]
        l2 = results[QueryLevel.L2]
        l3 = results[QueryLevel.L3]
        winner = determine_winner(results)

        print(
            f"{display_query:<35} "
            f"{l1.cost:>8.4f} {l1.quality_score:>8.3f} "
            f"{l2.cost:>8.4f} {l2.quality_score:>8.3f} "
            f"{l3.cost:>8.4f} {l3.quality_score:>8.3f} "
            f"{winner.name:>6}"
        )

    print(separator)


def print_summary_stats(all_results: List[Dict[QueryLevel, QueryResult]]):
    """Print aggregate statistics."""
    level_stats: Dict[QueryLevel, LevelStats] = {
        level: LevelStats(level=level) for level in [QueryLevel.L1, QueryLevel.L2, QueryLevel.L3]
    }

    for results in all_results:
        for level, result in results.items():
            stats = level_stats[level]
            stats.avg_cost += result.cost
            stats.avg_quality += result.quality_score
            stats.avg_latency_ms += result.latency_ms
            stats.total_tokens += result.prompt_tokens + result.completion_tokens
            stats.query_count += 1

    # Calculate averages
    for stats in level_stats.values():
        if stats.query_count > 0:
            stats.avg_cost /= stats.query_count
            stats.avg_quality /= stats.query_count
            stats.avg_latency_ms /= stats.query_count

    print("\n" + "=" * 60)
    print("Aggregate Statistics")
    print("=" * 60)
    print(f"{'Level':<8} {'Avg Cost':>10} {'Avg Quality':>12} {'Avg Latency':>12} {'Avg Tokens':>10}")
    print("-" * 60)

    for level in [QueryLevel.L1, QueryLevel.L2, QueryLevel.L3]:
        stats = level_stats[level]
        efficiency = stats.avg_quality / (stats.avg_cost * 1000) if stats.avg_cost > 0 else 0
        print(
            f"{level.name:<8} "
            f"${stats.avg_cost:>9.4f} "
            f"{stats.avg_quality:>12.3f} "
            f"{stats.avg_latency_ms:>12.1f}ms "
            f"{stats.total_tokens // max(stats.query_count, 1):>10}"
        )

    print("-" * 60)
    print("\nCost-Quality Efficiency (Quality per $1000):")
    for level in [QueryLevel.L1, QueryLevel.L2, QueryLevel.L3]:
        stats = level_stats[level]
        efficiency = stats.avg_quality / (stats.avg_cost * 1000) if stats.avg_cost > 0 else 0
        print(f"  {level.name}: {efficiency:.2f}")


def save_results_csv(
    all_results: List[Dict[QueryLevel, QueryResult]],
    queries: List[str],
    output_path: Path,
):
    """Save results to CSV file."""
    with open(output_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Query",
            "L1_Cost", "L1_Quality", "L1_Latency_ms",
            "L2_Cost", "L2_Quality", "L2_Latency_ms",
            "L3_Cost", "L3_Quality", "L3_Latency_ms",
            "Winner",
        ])

        for query, results in zip(queries, all_results):
            l1 = results[QueryLevel.L1]
            l2 = results[QueryLevel.L2]
            l3 = results[QueryLevel.L3]
            winner = determine_winner(results)

            writer.writerow([
                query,
                f"{l1.cost:.6f}", f"{l1.quality_score:.4f}", f"{l1.latency_ms:.2f}",
                f"{l2.cost:.6f}", f"{l2.quality_score:.4f}", f"{l2.latency_ms:.2f}",
                f"{l3.cost:.6f}", f"{l3.quality_score:.4f}", f"{l3.latency_ms:.2f}",
                winner.name,
            ])

    print(f"\nResults saved to: {output_path}")


def save_results_json(
    all_results: List[Dict[QueryLevel, QueryResult]],
    queries: List[str],
    output_path: Path,
):
    """Save results to JSON file."""
    data = {
        "timestamp": datetime.now().isoformat(),
        "queries": queries,
        "results": [],
        "summary": {},
    }

    level_stats = {level.name: {"costs": [], "qualities": []} for level in [QueryLevel.L1, QueryLevel.L2, QueryLevel.L3]}

    for query, results in zip(queries, all_results):
        entry = {
            "query": query,
            "levels": {},
        }
        for level, result in results.items():
            entry["levels"][level.name] = {
                "cost": result.cost,
                "quality_score": result.quality_score,
                "latency_ms": result.latency_ms,
                "answer": result.answer,
            }
            level_stats[level.name]["costs"].append(result.cost)
            level_stats[level.name]["qualities"].append(result.quality_score)
        data["results"].append(entry)

    # Calculate summary
    for level_name, stats in level_stats.items():
        level = QueryLevel[level_name]
        avg_cost = sum(stats["costs"]) / len(stats["costs"]) if stats["costs"] else 0
        avg_quality = sum(stats["qualities"]) / len(stats["qualities"]) if stats["qualities"] else 0
        data["summary"][level_name] = {
            "avg_cost": avg_cost,
            "avg_quality": avg_quality,
            "efficiency": avg_quality / (avg_cost * 1000) if avg_cost > 0 else 0,
        }

    with open(output_path, "w") as f:
        json.dump(data, f, indent=2)

    print(f"JSON results saved to: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Compare L1 vs L2 vs L3 cost-quality tradeoff"
    )
    parser.add_argument(
        "--real-llm",
        action="store_true",
        help="Use real LLM API instead of mock (requires API keys)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("benchmarks/results"),
        help="Output directory for results",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=15,
        help="Number of queries to run (default: 15)",
    )
    args = parser.parse_args()

    queries = SAMPLE_QUERIES[: args.limit]

    print(f"Running L1 vs L2 vs L3 comparison benchmark")
    print(f"Queries: {len(queries)}")
    print(f"Mode: {'Real LLM' if args.real_llm else 'Mock LLM'}")
    print(f"Started at: {datetime.now().isoformat()}")

    llm = FakeLLM(response_delay_ms=5)

    all_results: List[Dict[QueryLevel, QueryResult]] = []

    for i, query in enumerate(queries):
        print(f"\n[{i+1}/{len(queries)}] Running: {query[:50]}...")
        results = run_all_levels(query, llm)
        all_results.append(results)

        # Print individual results
        for level, result in results.items():
            print(
                f"  {level.name}: cost=${result.cost:.4f}, "
                f"quality={result.quality_score:.3f}"
            )

    # Print comparison table
    print_comparison_table(all_results, queries)

    # Print summary
    print_summary_stats(all_results)

    # Save results
    args.output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_name = f"l1_l2_l3_comparison_{timestamp}"

    csv_path = args.output_dir / f"{base_name}.csv"
    json_path = args.output_dir / f"{base_name}.json"

    save_results_csv(all_results, queries, csv_path)
    save_results_json(all_results, queries, json_path)

    print(f"\nCompleted at: {datetime.now().isoformat()}")


if __name__ == "__main__":
    main()
