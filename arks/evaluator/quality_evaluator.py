"""Quality evaluator with structured issues output."""

from typing import List

from arks.models.deepseek_r1 import DeepSeekR1Evaluator, EvaluationResult


class QualityEvaluator:
    """
    Quality evaluator using DeepSeek-R1.

    Provides structured issues for actionable feedback.
    """

    def __init__(self, evaluator_client: DeepSeekR1Evaluator):
        self._client = evaluator_client

    def evaluate(self, query: str, answer: str, contexts: List[str]) -> EvaluationResult:
        """
        Evaluate answer quality.

        Args:
            query: Original user question
            answer: Generated answer
            contexts: Source content used

        Returns:
            EvaluationResult with scores and issues
        """
        return self._client.evaluate(query, answer, contexts)
