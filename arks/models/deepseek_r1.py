"""DeepSeek-R1 Evaluator client."""

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import openai

from arks.config import ModelConfig
from arks.models.base import BaseLLMClient, LLMResponse
from arks.observability import GenerationEvent, MetricsCollector, estimate_token_cost
from arks.utils.tracing import get_trace_id


@dataclass
class EvaluationResult:
    """
    Result from the quality evaluator.

    Attributes:
        faithfulness: Score 0-1 for whether answer is grounded in context
        completeness: Score 0-1 for whether answer covers all query dimensions
        issues: List of specific issues found
        suggestions: List of suggestions for improvement
    """

    faithfulness: float
    completeness: float
    issues: List[str]
    suggestions: List[str]

    @property
    def overall(self) -> float:
        """Average of faithfulness and completeness."""
        return (self.faithfulness + self.completeness) / 2

    def should_stop(self) -> bool:
        """Whether quality is satisfactory (stop further processing)."""
        return self.faithfulness > 0.85 and self.completeness > 0.85

    def needs_explore(self) -> bool:
        """Whether multi-path exploration is needed."""
        return any(
            "missing" in issue.lower() or "incomplete" in issue.lower() for issue in self.issues
        )


class DeepSeekR1Evaluator(BaseLLMClient):
    """
    Evaluator client using DeepSeek-R1.

    Used for quality assessment with structured issues output.
    """

    SYSTEM_PROMPT = """你是一个质量评估专家。评估答案在以下维度的表现：

1. 忠实度 (Faithfulness): 答案是否在原文中有据可依？
2. 完备性 (Completeness): 是否覆盖了问题的所有维度？

请以JSON格式输出评估结果：
{
    "faithfulness": 0.0-1.0,
    "completeness": 0.0-1.0,
    "issues": ["具体问题1", "具体问题2"],
    "suggestions": ["建议1", "建议2"]
}"""

    def __init__(
        self,
        config: ModelConfig,
        collector: Optional[MetricsCollector] = None,
    ):
        self._config = config
        self._collector = collector
        self._client = openai.OpenAI(base_url=config.api_base, api_key=config.api_key)
        self._stats: Dict[str, float] = {
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "total_latency_ms": 0.0,
            "estimated_cost": 0.0,
        }

    @property
    def model_name(self) -> str:
        return self._config.model_name

    def generate(self, prompt: str, system_prompt: Optional[str] = None, **kwargs) -> LLMResponse:
        """Generate an evaluation response."""
        start = time.time()
        operation = kwargs.pop("_observability_operation", "generate")

        messages: list[Any] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        else:
            messages.append({"role": "system", "content": self.SYSTEM_PROMPT})
        messages.append({"role": "user", "content": prompt})

        response = self._client.chat.completions.create(
            model=self._config.model_name,
            messages=messages,
            temperature=self._config.temperature,
            max_tokens=self._config.max_tokens,
            **kwargs,
        )

        latency = (time.time() - start) * 1000
        usage = response.usage
        prompt_tokens = usage.prompt_tokens if usage else 0
        completion_tokens = usage.completion_tokens if usage else 0
        total_tokens = usage.total_tokens if usage else 0
        estimated_cost = estimate_token_cost(prompt_tokens, completion_tokens)
        self._stats["requests"] += 1
        self._stats["prompt_tokens"] += prompt_tokens
        self._stats["completion_tokens"] += completion_tokens
        self._stats["total_tokens"] += total_tokens
        self._stats["total_latency_ms"] += latency
        self._stats["estimated_cost"] += estimated_cost

        if self._collector is not None:
            self._collector.emit(
                GenerationEvent(
                    trace_id=get_trace_id() or "",
                    component=self.__class__.__name__,
                    operation=operation,
                    model_name=self.model_name,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    latency_ms=latency,
                    estimated_cost=estimated_cost,
                )
            )

        return LLMResponse(
            content=response.choices[0].message.content or "",
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
            latency_ms=latency,
        )

    def stats_snapshot(self) -> Dict[str, float]:
        """Return cumulative evaluator model usage statistics."""
        requests = self._stats["requests"]
        snapshot = dict(self._stats)
        snapshot["avg_latency_ms"] = (
            self._stats["total_latency_ms"] / requests if requests > 0 else 0.0
        )
        return snapshot

    def evaluate(self, query: str, answer: str, contexts: List[str]) -> EvaluationResult:
        """
        Evaluate answer quality against query and contexts.

        Args:
            query: Original user question
            answer: Generated answer
            contexts: Source content used for answer

        Returns:
            EvaluationResult with scores and issues
        """
        context_text = "\n\n".join([f"[文档{i + 1}]\n{c}" for i, c in enumerate(contexts)])

        prompt = f"""问题：{query}

答案：{answer}

原文：
{context_text}

请评估以上答案的质量。"""

        response = self.generate(prompt, _observability_operation="evaluate_answer")
        return self._parse_response(response.content)

    def _parse_response(self, content: str) -> EvaluationResult:
        """Parse JSON response from evaluator."""
        # Try to extract JSON from response
        json_match = re.search(r"\{[\s\S]*\}", content)
        if json_match:
            try:
                data = json.loads(json_match.group())
                return EvaluationResult(
                    faithfulness=data.get("faithfulness", 0.5),
                    completeness=data.get("completeness", 0.5),
                    issues=data.get("issues", []),
                    suggestions=data.get("suggestions", []),
                )
            except json.JSONDecodeError:
                pass

        # Fallback: return moderate scores
        return EvaluationResult(
            faithfulness=0.5, completeness=0.5, issues=["解析评估结果失败"], suggestions=["请重试"]
        )
