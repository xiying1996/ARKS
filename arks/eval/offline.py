"""Offline evaluation runner for retrieval and answer quality benchmarks."""

import inspect
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence


@dataclass
class EvalExample:
    """One labeled example for offline evaluation."""

    example_id: str
    query: str
    gold_node_ids: List[str] = field(default_factory=list)
    gold_answer_contains: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EvalRetrievalResult:
    """Per-example retrieval metrics."""

    example_id: str
    query: str
    retrieved_ids: List[str]
    reciprocal_rank: Dict[int, float]
    recall_at_k: Dict[int, float]
    ndcg_at_k: Dict[int, float]


@dataclass
class EvalAnswerResult:
    """Per-example answer metrics."""

    example_id: str
    query: str
    answer: str
    answer_hit: bool


@dataclass
class OfflineEvalReport:
    """Aggregate offline evaluation summary."""

    total_examples: int
    recall_at_k: Dict[int, float] = field(default_factory=dict)
    mrr_at_k: Dict[int, float] = field(default_factory=dict)
    ndcg_at_k: Dict[int, float] = field(default_factory=dict)
    answer_hit_rate: float = 0.0
    retrieval_results: List[EvalRetrievalResult] = field(default_factory=list)
    answer_results: List[EvalAnswerResult] = field(default_factory=list)


def load_eval_dataset(path: str) -> List[EvalExample]:
    """Load an evaluation dataset from a JSON file."""
    dataset_path = Path(path)
    with dataset_path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)

    examples: List[EvalExample] = []
    for index, item in enumerate(raw):
        examples.append(
            EvalExample(
                example_id=str(item.get("example_id", index)),
                query=str(item["query"]),
                gold_node_ids=[str(node_id) for node_id in item.get("gold_node_ids", [])],
                gold_answer_contains=[
                    str(snippet) for snippet in item.get("gold_answer_contains", [])
                ],
                metadata=dict(item.get("metadata", {})),
            )
        )
    return examples


class OfflineEvaluator:
    """Run labeled retrieval and answer evaluation against ARKS components."""

    def __init__(
        self,
        retriever: Optional[Any] = None,
        answer_runner: Optional[Callable[[EvalExample], Any]] = None,
    ):
        self._retriever = retriever
        self._answer_runner = answer_runner

    def evaluate_retrieval(
        self,
        dataset: Sequence[EvalExample],
        *,
        top_ks: Iterable[int] = (1, 3, 5, 10),
    ) -> OfflineEvalReport:
        """Evaluate retrieval quality using gold node ids."""
        if self._retriever is None:
            raise ValueError("retriever is required for retrieval evaluation")

        ordered_top_ks = sorted({int(value) for value in top_ks if int(value) > 0})
        max_k = max(ordered_top_ks, default=1)
        retrieval_results: List[EvalRetrievalResult] = []

        recall_totals = {k: 0.0 for k in ordered_top_ks}
        mrr_totals = {k: 0.0 for k in ordered_top_ks}
        ndcg_totals = {k: 0.0 for k in ordered_top_ks}

        for example in dataset:
            nodes = self._retriever.retrieve(example.query, top_k=max_k)
            retrieved_ids = [node.id for node in nodes]
            gold_ids = set(example.gold_node_ids)
            reciprocal_rank: Dict[int, float] = {}
            recall_at_k: Dict[int, float] = {}
            ndcg_at_k: Dict[int, float] = {}

            for k in ordered_top_ks:
                top_ids = retrieved_ids[:k]
                reciprocal_rank[k] = self._reciprocal_rank(top_ids, gold_ids)
                recall_at_k[k] = self._recall_at_k(top_ids, gold_ids)
                ndcg_at_k[k] = self._ndcg_at_k(top_ids, gold_ids)
                recall_totals[k] += recall_at_k[k]
                mrr_totals[k] += reciprocal_rank[k]
                ndcg_totals[k] += ndcg_at_k[k]

            retrieval_results.append(
                EvalRetrievalResult(
                    example_id=example.example_id,
                    query=example.query,
                    retrieved_ids=retrieved_ids,
                    reciprocal_rank=reciprocal_rank,
                    recall_at_k=recall_at_k,
                    ndcg_at_k=ndcg_at_k,
                )
            )

        total_examples = len(dataset)
        return OfflineEvalReport(
            total_examples=total_examples,
            recall_at_k={
                k: recall_totals[k] / total_examples if total_examples > 0 else 0.0
                for k in ordered_top_ks
            },
            mrr_at_k={
                k: mrr_totals[k] / total_examples if total_examples > 0 else 0.0
                for k in ordered_top_ks
            },
            ndcg_at_k={
                k: ndcg_totals[k] / total_examples if total_examples > 0 else 0.0
                for k in ordered_top_ks
            },
            retrieval_results=retrieval_results,
        )

    async def evaluate_answers(
        self,
        dataset: Sequence[EvalExample],
        *,
        answer_runner: Optional[Callable[[EvalExample], Any]] = None,
    ) -> OfflineEvalReport:
        """Evaluate final answers against gold answer snippets."""
        runner = answer_runner or self._answer_runner
        if runner is None:
            raise ValueError("answer_runner is required for answer evaluation")

        answer_results: List[EvalAnswerResult] = []
        hits = 0

        for example in dataset:
            answer = await self._run_answer(runner, example)
            answer_hit = self._answer_hit(answer, example.gold_answer_contains)
            hits += 1 if answer_hit else 0
            answer_results.append(
                EvalAnswerResult(
                    example_id=example.example_id,
                    query=example.query,
                    answer=answer,
                    answer_hit=answer_hit,
                )
            )

        total_examples = len(dataset)
        return OfflineEvalReport(
            total_examples=total_examples,
            answer_hit_rate=hits / total_examples if total_examples > 0 else 0.0,
            answer_results=answer_results,
        )

    async def evaluate(
        self,
        dataset: Sequence[EvalExample],
        *,
        top_ks: Iterable[int] = (1, 3, 5, 10),
        answer_runner: Optional[Callable[[EvalExample], Any]] = None,
    ) -> OfflineEvalReport:
        """Run retrieval and answer evaluation and merge the summary."""
        retrieval_report = self.evaluate_retrieval(dataset, top_ks=top_ks)
        answer_report = await self.evaluate_answers(dataset, answer_runner=answer_runner)
        return OfflineEvalReport(
            total_examples=retrieval_report.total_examples,
            recall_at_k=retrieval_report.recall_at_k,
            mrr_at_k=retrieval_report.mrr_at_k,
            ndcg_at_k=retrieval_report.ndcg_at_k,
            answer_hit_rate=answer_report.answer_hit_rate,
            retrieval_results=retrieval_report.retrieval_results,
            answer_results=answer_report.answer_results,
        )

    def _recall_at_k(self, retrieved_ids: Sequence[str], gold_ids: set[str]) -> float:
        """Compute recall at k for one example."""
        if not gold_ids:
            return 0.0
        return len(set(retrieved_ids) & gold_ids) / len(gold_ids)

    def _reciprocal_rank(self, retrieved_ids: Sequence[str], gold_ids: set[str]) -> float:
        """Compute reciprocal rank for one example."""
        for index, node_id in enumerate(retrieved_ids, start=1):
            if node_id in gold_ids:
                return 1.0 / index
        return 0.0

    def _ndcg_at_k(self, retrieved_ids: Sequence[str], gold_ids: set[str]) -> float:
        """Compute nDCG@k for binary relevance labels."""
        if not gold_ids:
            return 0.0

        dcg = 0.0
        for index, node_id in enumerate(retrieved_ids, start=1):
            if node_id in gold_ids:
                dcg += 1.0 / self._log2(index + 1)

        ideal_hits = min(len(gold_ids), len(retrieved_ids))
        if ideal_hits == 0:
            return 0.0

        idcg = sum(1.0 / self._log2(index + 1) for index in range(1, ideal_hits + 1))
        return dcg / idcg if idcg > 0 else 0.0

    def _answer_hit(self, answer: str, gold_snippets: Sequence[str]) -> bool:
        """Check whether the answer contains at least one expected snippet."""
        if not gold_snippets:
            return False
        normalized_answer = answer.lower()
        return any(snippet.lower() in normalized_answer for snippet in gold_snippets)

    async def _run_answer(self, runner: Callable[[EvalExample], Any], example: EvalExample) -> str:
        """Execute a sync or async answer runner and normalize its output."""
        result = runner(example)
        if inspect.isawaitable(result):
            result = await result

        if hasattr(result, "answer"):
            return str(result.answer)
        return str(result)

    def _log2(self, value: float) -> float:
        """Compute log base 2 without importing the full math module everywhere."""
        return math.log2(value)
