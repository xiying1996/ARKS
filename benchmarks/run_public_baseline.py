#!/usr/bin/env python3
"""CLI for running the bilingual public baseline benchmark suite.

Supports layered execution:
  - Daily dev: --dry-run, --validate, --sample-one, --sample-size
  - Formal eval: --full (indexed), --force (rebuild)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from arks.benchmark import (
    BenchmarkRunner,
    BenchmarkSuiteReport,
    PUBLIC_BASELINE_DATASETS,
    BILINGUAL_PUBLIC_BASELINE_SUITE,
)
from arks.benchmark.types import DatasetManifest

from benchmarks.baseline_system import BaselineSystemAdapter, LARGE_RETRIEVAL_DATASETS


# ---------------------------------------------------------------------------
# Aliases — CLI name -> registry key
# ---------------------------------------------------------------------------

ALIASES: Dict[str, str] = {
    "scifact": "beir_scifact_en",
    "hotpotqa": "beir_hotpotqa_en",
    "miracl_zh": "miracl_zh",
    "dureader": "dureader_retrieval_zh",
    "qasper": "qasper_en",
    "longbench": "longbench_multifieldqa_zh",
}


# ---------------------------------------------------------------------------
# Mode classification
# ---------------------------------------------------------------------------

DATASET_MODES: Dict[str, str] = {
    "beir_scifact_en": "full",
    "beir_hotpotqa_en": "dry_run",
    "miracl_zh": "dry_run",
    "dureader_retrieval_zh": "dry_run",
    "qasper_en": "smoke_test",
    "longbench_multifieldqa_zh": "full",
}


def resolve_mode(name: str, full: bool = False) -> str:
    base = DATASET_MODES.get(name, "dry_run")
    if base == "dry_run":
        return "dry_run"
    if full:
        return base  # full or smoke_test
    # Default: downgrade full to dry_run for large retrieval, keep smoke_test
    if base == "full" and name in LARGE_RETRIEVAL_DATASETS:
        return "dry_run"
    return base


# ---------------------------------------------------------------------------
# CLI result dataclass — unified schema for all execution modes
# ---------------------------------------------------------------------------

@dataclass
class CLIResult:
    name: str
    mode: str  # "full" | "dry_run" | "smoke_test" | "validate" | "sample"
    task: str
    language: str
    strategy: str = "hybrid"  # "bm25" | "semantic" | "hybrid"
    # full / smoke_test / sample (when running full eval)
    total_examples: Optional[int] = None
    recall_at_k: Optional[Dict[int, float]] = None
    mrr_at_k: Optional[Dict[int, float]] = None
    ndcg_at_k: Optional[Dict[int, float]] = None
    answer_hit_rate: Optional[float] = None
    # dry_run / validate
    files: Optional[Dict[str, int]] = None
    num_examples: Optional[int] = None
    num_corpus: Optional[int] = None
    # sample (lightweight, printed)
    sample: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        # Remove None fields for cleaner output
        return {k: v for k, v in result.items() if v is not None}


# ---------------------------------------------------------------------------
# Streaming utilities — O(1) memory for arbitrarily large files
# ---------------------------------------------------------------------------

def stream_count_manifest(manifest: DatasetManifest) -> Dict[str, int]:
    """Stream-count lines in manifest files WITHOUT loading dataset into memory."""
    root = Path(manifest.root_dir)
    counts: Dict[str, int] = {}

    for key, rel_path in manifest.files.items():
        path = root / rel_path
        if not path.exists():
            counts[key] = 0
            continue

        # BEIR qrels file has a header line "query-id\tcorpus-id\tscore"
        is_beir_qrel = key == "qrels" and manifest.adapter == "beir"

        with path.open("rb") as f:
            if is_beir_qrel:
                next(f)  # skip header
            counts[key] = sum(1 for _ in f)

    return counts


def reservoir_sample(
    path: Path,
    k: int,
    seed: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Reservoir-sample k rows from a JSONL file in O(n) time, O(k) memory."""
    rng = random.Random(seed)
    reservoir: List[Dict[str, Any]] = []

    for i, line in enumerate(path.open("r", encoding="utf-8")):
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if i < k:
            reservoir.append(obj)
        else:
            j = rng.randint(0, i)
            if j < k:
                reservoir[j] = obj

    return reservoir


# ---------------------------------------------------------------------------
# Core run logic
# ---------------------------------------------------------------------------

async def run_one(
    manifest: DatasetManifest,
    runner: BenchmarkRunner,
    system: BaselineSystemAdapter,
    *,
    dry_run: bool = False,
    validate: bool = False,
    sample_one: bool = False,
    sample_size: Optional[int] = None,
    sample_seed: Optional[int] = None,
    full: bool = False,
    strategy: str = "hybrid",
) -> CLIResult:
    """Run one dataset through the appropriate execution path."""
    name = manifest.name
    task = manifest.task
    language = manifest.language
    mode = resolve_mode(name, full=full)

    # ---- Dry-run path: stream-count only ---------------------------------
    if dry_run or mode == "dry_run":
        counts = stream_count_manifest(manifest)
        return CLIResult(
            name=name,
            mode="dry_run",
            task=task,
            language=language,
            files=counts,
        )

    # ---- Validate path: load dataset, no index, print counts ------------
    if validate:
        try:
            dataset = runner.load_dataset(manifest)
            return CLIResult(
                name=name,
                mode="validate",
                task=task,
                language=language,
                num_examples=len(dataset.examples),
                num_corpus=len(dataset.corpus),
            )
        except Exception as exc:
            return CLIResult(
                name=name,
                mode="validate",
                task=task,
                language=language,
                error=str(exc),
            )

    # ---- Sample-one path: load + random pick -----------------------------
    if sample_one or sample_size:
        k = sample_size or 1
        try:
            dataset = runner.load_dataset(manifest)
            if k == 1:
                ex = random.choice(dataset.examples) if dataset.examples else None
                sample = _example_to_dict(ex) if ex else None
            else:
                examples = random.sample(
                    dataset.examples, min(k, len(dataset.examples))
                )
                sample = [_example_to_dict(ex) for ex in examples]
            return CLIResult(
                name=name,
                mode="sample",
                task=task,
                language=language,
                num_examples=len(dataset.examples),
                num_corpus=len(dataset.corpus),
                sample=sample,
            )
        except Exception as exc:
            return CLIResult(
                name=name,
                mode="sample",
                task=task,
                language=language,
                error=str(exc),
            )

    # ---- Full evaluation path -------------------------------------------
    try:
        report = await runner.run_dataset(manifest, system)
        report.mode = mode
        return CLIResult(
            name=name,
            mode=mode,
            task=task,
            language=language,
            strategy=strategy,
            total_examples=report.report.total_examples,
            recall_at_k=dict(report.report.recall_at_k),
            mrr_at_k=dict(report.report.mrr_at_k),
            ndcg_at_k=dict(report.report.ndcg_at_k),
            answer_hit_rate=report.report.answer_hit_rate,
        )
    except NotImplementedError as exc:
        # Large retrieval adapter raised — fall back to dry_run
        counts = stream_count_manifest(manifest)
        return CLIResult(
            name=name,
            mode="dry_run",
            task=task,
            language=language,
            strategy=strategy,
            files=counts,
            error=f"NotImplementedError (downgraded to dry_run): {exc}",
        )
    except Exception as exc:
        return CLIResult(
            name=name,
            mode=mode,
            task=task,
            language=language,
            strategy=strategy,
            error=str(exc),
        )


def _example_to_dict(ex) -> Dict[str, Any]:
    return {
        "example_id": ex.example_id,
        "query": ex.query,
        "gold_node_ids": ex.gold_node_ids,
        "gold_answer_contains": ex.gold_answer_contains,
    }


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def print_sample(result: CLIResult) -> None:
    print(f"\n=== Sample from {result.name} ===")
    print(f"  mode: {result.mode}")
    print(f"  total examples: {result.num_examples}")
    print(f"  total corpus: {result.num_corpus}")
    sample = result.sample
    if sample:
        if isinstance(sample, list):
            for i, item in enumerate(sample):
                print(f"\n  --- Example {i+1} ---")
                print(f"    ID: {item.get('example_id')}")
                print(f"    query: {item.get('query', '')[:80]}")
                print(f"    gold_node_ids: {item.get('gold_node_ids', [])[:5]}")
                print(f"    gold_answer_contains: {item.get('gold_answer_contains', [])[:3]}")
        else:
            print(f"    ID: {sample.get('example_id')}")
            print(f"    query: {sample.get('query', '')[:80]}")
            print(f"    gold_node_ids: {sample.get('gold_node_ids', [])[:5]}")
            print(f"    gold_answer_contains: {sample.get('gold_answer_contains', [])[:3]}")


def print_dry_run(result: CLIResult) -> None:
    print(f"\n=== {result.name} (dry_run) ===")
    print(f"  task: {result.task}, language: {result.language}")
    if result.files:
        for key, count in result.files.items():
            print(f"    {key}: {count:,}")


def print_result(result: CLIResult) -> None:
    if result.mode == "sample":
        print_sample(result)
        return
    if result.mode == "dry_run":
        print_dry_run(result)
        return

    print(f"\n=== {result.name} [{result.mode}] strategy={result.strategy} ===")
    if result.error:
        print(f"  ERROR: {result.error}")
        return
    print(f"  task: {result.task}, language: {result.language}")
    print(f"  total_examples: {result.total_examples}")
    if result.answer_hit_rate is not None:
        print(f"  answer_hit_rate: {result.answer_hit_rate:.4f}")
    if result.recall_at_k:
        for k in sorted(result.recall_at_k.keys()):
            print(f"  recall@{k}: {result.recall_at_k[k]:.4f}")
    if result.mrr_at_k:
        for k in sorted(result.mrr_at_k.keys()):
            print(f"  mrr@{k}: {result.mrr_at_k[k]:.4f}")


def write_json_output(results: List[CLIResult], output_dir: Path, prefix: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"{prefix}_{timestamp}.json"
    path = output_dir / filename
    with path.open("w", encoding="utf-8") as f:
        json.dump(
            {
                "timestamp": timestamp,
                "results": [r.to_dict() for r in results],
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    return path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

DEFAULT_OUTPUT_DIR = Path("benchmarks/results")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--dataset",
        help="Single dataset name (supports aliases: scifact, hotpotqa, miracl_zh, "
             "dureader, qasper, longbench)",
    )
    parser.add_argument(
        "--suite",
        action="store_true",
        help="Run the full bilingual_public_baseline suite with layered modes",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Stream-count all files without loading datasets (zero API cost)",
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Load dataset and print example/corpus counts (no index building)",
    )
    parser.add_argument(
        "--sample-one",
        action="store_true",
        help="Print one randomly selected example (for inspection)",
    )
    parser.add_argument(
        "--sample-size",
        type=int,
        metavar="N",
        help="Run evaluation on N randomly sampled examples",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        metavar="S",
        help="Random seed for reproducibility (default: not set)",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Enable full evaluation mode (build indexes, run complete metrics)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force rebuild of cached indexes (ignored in non-full mode)",
    )
    parser.add_argument(
        "--strategy",
        choices=["bm25", "semantic", "hybrid"],
        default="hybrid",
        help="Retrieval strategy for scifact (default: hybrid = BM25 + semantic RRF fusion)",
    )
    parser.add_argument(
        "--embedding-model",
        type=str,
        default="all-MiniLM-L6-v2",
        metavar="MODEL",
        help="Sentence embedding model for semantic search (default: all-MiniLM-L6-v2)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        metavar="DIR",
        help=f"Output directory (default: {DEFAULT_OUTPUT_DIR})",
    )
    return parser


def resolve_name(name_or_alias: str) -> str:
    """Resolve a CLI name or alias to a registry key."""
    if name_or_alias in PUBLIC_BASELINE_DATASETS:
        return name_or_alias
    if name_or_alias in ALIASES:
        return ALIASES[name_or_alias]
    raise ValueError(
        f"unknown dataset '{name_or_alias}'. "
        f"Valid names: {list(PUBLIC_BASELINE_DATASETS.keys())}. "
        f"Aliases: {list(ALIASES.keys())}"
    )


async def async_main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    # ============================================================================
    # 启用日志和Metrics系统
    # ============================================================================
    from datetime import datetime
    from arks.utils.tracing import configure_logging
    from arks.observability import MetricsCollector, JSONLMetricsSink, InMemoryMetricsSink
    
    # 配置结构化日志
    configure_logging(level="INFO")
    print("✅ Structured logging enabled at level: INFO")
    
    # 设置metrics收集
    metrics_dir = args.output / datetime.now().strftime("logs_%Y%m%d_%H%M%S")
    metrics_dir.mkdir(parents=True, exist_ok=True)
    json_sink = JSONLMetricsSink(str(metrics_dir / "metrics.jsonl"))
    memory_sink = InMemoryMetricsSink()
    collector = MetricsCollector(sinks=[json_sink, memory_sink])
    print(f"✅ Metrics collection enabled")
    print(f"   📊 Metrics file: {metrics_dir / 'metrics.jsonl'}")
    print(f"   📁 Session dir: {metrics_dir}")
    
    # ============================================================================
    # 原有逻辑继续
    # ============================================================================

    # Seed RNG for reproducibility
    if args.seed is not None:
        random.seed(args.seed)

    runner = BenchmarkRunner()
    strategy = args.strategy
    system = BaselineSystemAdapter(
        reuse_index=not args.force,
        rebuild_index=args.force,
        strategy=strategy,
        embedding_model=args.embedding_model,
    )

    results: List[CLIResult] = []

    # ---- Single dataset ---------------------------------------------------
    if args.dataset:
        name = resolve_name(args.dataset)
        manifest = PUBLIC_BASELINE_DATASETS[name]
        result = await run_one(
            manifest,
            runner,
            system,
            dry_run=args.dry_run,
            validate=args.validate,
            sample_one=args.sample_one,
            sample_size=args.sample_size,
            sample_seed=args.seed,
            full=args.full,
            strategy=strategy,
        )
        results.append(result)
        print_result(result)

    # ---- Full suite ------------------------------------------------------
    elif args.suite:
        manifests = BILINGUAL_PUBLIC_BASELINE_SUITE.datasets
        print(f"Running bilingual_public_baseline suite ({len(manifests)} datasets)")
        print(f"  --full={args.full} --force={args.force} --dry-run={args.dry_run} --strategy={strategy}")
        for manifest in manifests:
            result = await run_one(
                manifest,
                runner,
                system,
                dry_run=args.dry_run,
                validate=args.validate,
                sample_one=args.sample_one,
                sample_size=args.sample_size,
                sample_seed=args.seed,
                full=args.full,
                strategy=strategy,
            )
            results.append(result)
            print_result(result)
            # Brief pause so output is interleavable
            await asyncio.sleep(0.01)

    else:
        parser.print_help()
        return

    # ---- Write JSON output ------------------------------------------------
    if results:
        output_path = write_json_output(results, args.output, "bilingual_public_baseline")
        print(f"\nResults written to: {output_path}")


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
