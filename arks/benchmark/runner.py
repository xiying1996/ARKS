"""Runner for standalone benchmark suites and dataset manifests."""

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol, cast

from arks.benchmark.adapters import ADAPTER_REGISTRY
from arks.benchmark.types import BenchmarkDataset, DatasetManifest, SuiteManifest
from arks.eval import EvalExample, OfflineEvalReport, OfflineEvaluator


class SystemAdapter(Protocol):
    """Protocol for wiring the benchmark runner to a concrete QA system."""

    def prepare_dataset(self, dataset: BenchmarkDataset) -> Any:
        """Optional hook to build or swap the index for one dataset."""

    def get_retriever(self, dataset: BenchmarkDataset) -> Any:
        """Return the retriever instance for this dataset."""

    def get_answer_runner(
        self,
        dataset: BenchmarkDataset,
    ) -> Optional[Callable[[EvalExample], Any]]:
        """Return the answer runner for this dataset."""


@dataclass
class CallableSystemAdapter:
    """Simple adapter built from a few callables."""

    prepare_fn: Optional[Callable[[BenchmarkDataset], Any]] = None
    retriever_fn: Optional[Callable[[BenchmarkDataset], Any]] = None
    answer_runner_fn: Optional[
        Callable[[BenchmarkDataset], Optional[Callable[[EvalExample], Any]]]
    ] = None

    def prepare_dataset(self, dataset: BenchmarkDataset) -> Any:
        if self.prepare_fn is None:
            return None
        return self.prepare_fn(dataset)

    def get_retriever(self, dataset: BenchmarkDataset) -> Any:
        if self.retriever_fn is None:
            return None
        return self.retriever_fn(dataset)

    def get_answer_runner(
        self,
        dataset: BenchmarkDataset,
    ) -> Optional[Callable[[EvalExample], Any]]:
        if self.answer_runner_fn is None:
            return None
        return self.answer_runner_fn(dataset)


@dataclass
class BenchmarkDatasetReport:
    """Report for one dataset run."""

    manifest: DatasetManifest
    dataset: BenchmarkDataset
    report: OfflineEvalReport
    mode: str = "full"

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the report into a JSON-safe structure."""
        return {
            "manifest": self.manifest.to_dict(),
            "dataset": self.dataset.to_dict(),
            "report": {
                "total_examples": self.report.total_examples,
                "recall_at_k": dict(self.report.recall_at_k),
                "mrr_at_k": dict(self.report.mrr_at_k),
                "ndcg_at_k": dict(self.report.ndcg_at_k),
                "answer_hit_rate": self.report.answer_hit_rate,
            },
            "mode": self.mode,
        }


@dataclass
class BenchmarkSuiteReport:
    """Report for a whole suite run."""

    suite: SuiteManifest
    datasets: List[BenchmarkDatasetReport] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize suite report."""
        return {
            "suite": self.suite.to_dict(),
            "datasets": [dataset.to_dict() for dataset in self.datasets],
        }


class BenchmarkRunner:
    """Load manifests, connect a system adapter, and produce benchmark reports."""

    def __init__(self, adapter_registry: Optional[Dict[str, Any]] = None):
        self._adapters = dict(adapter_registry or ADAPTER_REGISTRY)

    def load_dataset(self, manifest: DatasetManifest) -> BenchmarkDataset:
        """Load one dataset manifest through the registered adapter."""
        if manifest.adapter not in self._adapters:
            raise ValueError(f"unknown dataset adapter: {manifest.adapter}")
        return cast(BenchmarkDataset, self._adapters[manifest.adapter].load(manifest))

    async def run_dataset(
        self,
        manifest: DatasetManifest,
        system: SystemAdapter,
        *,
        top_ks: Optional[List[int]] = None,
    ) -> BenchmarkDatasetReport:
        """Run one dataset against the provided system adapter."""
        dataset = self.load_dataset(manifest)
        await self._maybe_await(system.prepare_dataset(dataset))

        retriever = system.get_retriever(dataset)
        answer_runner = system.get_answer_runner(dataset)
        evaluator = OfflineEvaluator(retriever=retriever, answer_runner=answer_runner)

        if dataset.task == "retrieval":
            report = evaluator.evaluate_retrieval(
                dataset.examples,
                top_ks=top_ks or manifest.config.get("top_ks", [1, 3, 5, 10]),
            )
        elif dataset.task == "answer":
            report = await evaluator.evaluate_answers(dataset.examples)
        elif dataset.task == "hybrid":
            report = await evaluator.evaluate(
                dataset.examples,
                top_ks=top_ks or manifest.config.get("top_ks", [1, 3, 5, 10]),
            )
        else:
            raise ValueError(f"unsupported dataset task: {dataset.task}")

        return BenchmarkDatasetReport(
            manifest=manifest,
            dataset=dataset,
            report=report,
        )

    async def run_suite(
        self,
        suite: SuiteManifest,
        system: SystemAdapter,
        *,
        top_ks: Optional[List[int]] = None,
    ) -> BenchmarkSuiteReport:
        """Run a whole suite sequentially."""
        reports: List[BenchmarkDatasetReport] = []
        for manifest in suite.datasets:
            reports.append(await self.run_dataset(manifest, system, top_ks=top_ks))
        return BenchmarkSuiteReport(suite=suite, datasets=reports)

    async def _maybe_await(self, value: Any) -> Any:
        """Await async prepare hooks transparently."""
        if inspect.isawaitable(value):
            return await value
        return value
