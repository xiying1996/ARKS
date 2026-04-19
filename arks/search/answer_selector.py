"""Answer selector for competition among candidates."""

import json
from dataclasses import dataclass
from typing import List, Optional

from arks.domain.query import QueryLevel
from arks.models.base import BaseLLMClient
from arks.observability import MetricsCollector, SelectorEvent
from arks.search.parallel_engine import SearchResult
from arks.utils.tracing import get_trace_id


@dataclass
class CompetitionResult:
    """
    Result from answer competition.

    Attributes:
        selected_answer: The winning answer
        selected_level: Strategy level of winning answer
        selected_query: Query that produced winning answer
        selected_score: Quality score of winning answer
        runner_up: Runner-up answer if available
        reason: Reason for selection
    """

    selected_answer: str
    selected_level: QueryLevel
    selected_query: str
    selected_score: float
    runner_up: str = ""
    reason: str = ""
    selection_mode: str = "highest_score"
    score_gap: float = 0.0
    llm_used: bool = False
    fallback_used: bool = False
    candidate_count: int = 0
    valid_candidate_count: int = 0
    evidence_score: float = 0.0
    source_count: int = 0
    context_count: int = 0


@dataclass
class CandidateAssessment:
    """Internal scorecard for evidence-aware answer selection."""

    result: SearchResult
    selection_score: float
    evidence_score: float
    source_count: int
    context_count: int


class AnswerSelector:
    """
    Answer competition mechanism.

    Multiple candidate answers compete, and the best is selected.
    Uses either score-based selection or LLM judgment.
    """

    def __init__(
        self,
        llm_client: BaseLLMClient,
        collector: Optional[MetricsCollector] = None,
    ):
        self._llm = llm_client
        self._collector = collector

    def select(self, results: List[SearchResult]) -> CompetitionResult:
        """
        Select the best answer from multiple candidates.

        Args:
            results: List of SearchResults

        Returns:
            CompetitionResult with selected answer
        """
        if not results:
            raise ValueError("No results to select from")

        # Filter out empty/failed results
        valid_results = [r for r in results if r.answer and r.quality_score > 0]
        if not valid_results:
            raise ValueError("No valid results to select from")

        assessed_results = sorted(
            [self._assess(result) for result in valid_results],
            key=lambda item: item.selection_score,
            reverse=True,
        )

        if len(assessed_results) == 1:
            assessed = assessed_results[0]
            r = assessed.result
            result = CompetitionResult(
                selected_answer=r.answer,
                selected_level=r.level,
                selected_query=r.query,
                selected_score=assessed.selection_score,
                reason="only_valid_candidate",
                selection_mode="only_valid_candidate",
                candidate_count=len(results),
                valid_candidate_count=len(valid_results),
                evidence_score=assessed.evidence_score,
                source_count=assessed.source_count,
                context_count=assessed.context_count,
            )
            self._emit_event(result)
            return result

        best = assessed_results[0]

        # Check for dominant win (score significantly higher than others)
        if len(assessed_results) > 1:
            second_best = assessed_results[1]
            score_gap = best.selection_score - second_best.selection_score

            if score_gap > 0.12:
                result = CompetitionResult(
                    selected_answer=best.result.answer,
                    selected_level=best.result.level,
                    selected_query=best.result.query,
                    selected_score=best.selection_score,
                    runner_up=second_best.result.answer,
                    reason=f"evidence_dominant_win ({score_gap:.2f} gap)",
                    selection_mode="dominant_win",
                    score_gap=score_gap,
                    candidate_count=len(results),
                    valid_candidate_count=len(valid_results),
                    evidence_score=best.evidence_score,
                    source_count=best.source_count,
                    context_count=best.context_count,
                )
                self._emit_event(result)
                return result

        # Use LLM for final judgment on close cases
        if len(assessed_results) >= 2:
            result = self._llm_judge(
                assessed_results[:3],
                candidate_count=len(results),
                valid_candidate_count=len(valid_results),
            )
            self._emit_event(result)
            return result

        result = CompetitionResult(
            selected_answer=best.result.answer,
            selected_level=best.result.level,
            selected_query=best.result.query,
            selected_score=best.selection_score,
            reason="highest_selection_score",
            selection_mode="highest_score",
            candidate_count=len(results),
            valid_candidate_count=len(valid_results),
            evidence_score=best.evidence_score,
            source_count=best.source_count,
            context_count=best.context_count,
        )
        self._emit_event(result)
        return result

    def _llm_judge(
        self,
        top_results: List[CandidateAssessment],
        candidate_count: int,
        valid_candidate_count: int,
    ) -> CompetitionResult:
        """
        Use LLM to judge which answer is best.

        Args:
            top_results: Top 3 results to compare

        Returns:
            CompetitionResult with LLM's choice
        """
        prompt = f"""请从以下 {len(top_results)} 个候选答案中选择最佳的一个。

问题：{top_results[0].result.query}

候选答案：
"""

        for i, assessed in enumerate(top_results, 1):
            r = assessed.result
            preview = r.answer[:300] + "..." if len(r.answer) > 300 else r.answer
            prompt += f"""
候选 {i} (选择分: {assessed.selection_score:.2f}, 质量分: {r.quality_score:.2f}, 证据分: {assessed.evidence_score:.2f}, 方法: L{r.level.value}, 来源数: {assessed.source_count}, 片段数: {assessed.context_count}):
Faithfulness={r.faithfulness:.2f}, Completeness={r.completeness:.2f}, Issues={r.issues[:3]}
{preview}
"""

        prompt += """
请选择最佳答案，输出JSON格式：
{
    "selected": 1,
    "reason": "选择理由（简短）"
}"""

        response = self._llm.generate(prompt, _observability_operation="judge_candidates")

        try:
            decision = json.loads(response.content)
            selected_idx = decision["selected"] - 1
            selected = top_results[selected_idx]

            # Find runner-up
            runner_up = ""
            if len(top_results) > 1:
                runner_idx = 0 if selected_idx != 0 else 1
                runner_up = top_results[runner_idx].result.answer

            return CompetitionResult(
                selected_answer=selected.result.answer,
                selected_level=selected.result.level,
                selected_query=selected.result.query,
                selected_score=selected.selection_score,
                runner_up=runner_up,
                reason=f"llm_judge: {decision.get('reason', '')}",
                selection_mode="llm_judge",
                score_gap=max(
                    top_results[0].selection_score - top_results[1].selection_score,
                    0.0,
                )
                if len(top_results) > 1
                else 0.0,
                llm_used=True,
                candidate_count=candidate_count,
                valid_candidate_count=valid_candidate_count,
                evidence_score=selected.evidence_score,
                source_count=selected.source_count,
                context_count=selected.context_count,
            )

        except (json.JSONDecodeError, IndexError, KeyError):
            # Fallback to highest score
            best = top_results[0]
            runner_up = top_results[1].result.answer if len(top_results) > 1 else ""

            return CompetitionResult(
                selected_answer=best.result.answer,
                selected_level=best.result.level,
                selected_query=best.result.query,
                selected_score=best.selection_score,
                runner_up=runner_up,
                reason="llm_judge_failed_fallback",
                selection_mode="llm_judge_failed_fallback",
                score_gap=max(
                    top_results[0].selection_score - top_results[1].selection_score,
                    0.0,
                )
                if len(top_results) > 1
                else 0.0,
                llm_used=True,
                fallback_used=True,
                candidate_count=candidate_count,
                valid_candidate_count=valid_candidate_count,
                evidence_score=best.evidence_score,
                source_count=best.source_count,
                context_count=best.context_count,
            )

    def _assess(self, result: SearchResult) -> CandidateAssessment:
        """Build an evidence-aware selection score for one candidate."""
        source_count = self._source_count(result)
        context_count = len([context for context in result.contexts if str(context).strip()])
        evidence_score = self._evidence_score(result, source_count, context_count)
        selection_score = self._selection_score(result, evidence_score)
        return CandidateAssessment(
            result=result,
            selection_score=selection_score,
            evidence_score=evidence_score,
            source_count=source_count,
            context_count=context_count,
        )

    def _selection_score(self, result: SearchResult, evidence_score: float) -> float:
        """Combine answer quality and evidence richness into one score."""
        issue_penalty = 0.0
        severe_markers = ("unfaithful", "unsupported", "contradict", "conflict")
        medium_markers = ("budget_exhausted", "missing relevant", "stopped_early")
        lower_issues = " ".join(issue.lower() for issue in result.issues)
        if any(marker in lower_issues for marker in severe_markers):
            issue_penalty += 0.2
        elif any(marker in lower_issues for marker in medium_markers):
            issue_penalty += 0.08

        score = (result.quality_score * 0.75) + (evidence_score * 0.25) - issue_penalty
        return max(0.0, min(1.0, score))

    def _evidence_score(
        self,
        result: SearchResult,
        source_count: int,
        context_count: int,
    ) -> float:
        """Estimate how strong and diverse the supporting evidence is."""
        normalized_contexts = min(context_count / 4.0, 1.0)
        normalized_sources = min(source_count / 3.0, 1.0)
        faithfulness_bonus = min(result.faithfulness, 1.0) * 0.15
        score = (normalized_contexts * 0.5) + (normalized_sources * 0.35) + faithfulness_bonus
        return max(0.0, min(1.0, score))

    def _source_count(self, result: SearchResult) -> int:
        """Count unique evidence sources, falling back to contexts when needed."""
        source_keys = set(result.source_files or result.source_ids)
        if source_keys:
            return len(source_keys)
        if result.contexts:
            return len(result.contexts)
        return 0

    def _emit_event(self, result: CompetitionResult) -> None:
        """Emit a selector event when a collector is configured."""
        if self._collector is None:
            return

        self._collector.emit(
            SelectorEvent(
                trace_id=get_trace_id() or "",
                candidate_count=result.candidate_count,
                valid_candidate_count=result.valid_candidate_count,
                selected_level=f"L{result.selected_level.value}",
                selected_query=result.selected_query,
                selected_score=result.selected_score,
                selection_mode=result.selection_mode,
                score_gap=result.score_gap,
                llm_used=result.llm_used,
                fallback_used=result.fallback_used,
                selected_evidence_score=result.evidence_score,
                selected_source_count=result.source_count,
                selected_context_count=result.context_count,
                reason=result.reason,
            )
        )
