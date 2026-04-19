"""Qwen2.5-7B Router client."""

import time
from typing import Any, Dict, Optional

import openai

from arks.config import ModelConfig
from arks.models.base import BaseLLMClient, LLMResponse
from arks.observability import GenerationEvent, MetricsCollector, estimate_token_cost
from arks.utils.tracing import get_trace_id


class QwenRouterClient(BaseLLMClient):
    """
    Router client using Qwen2.5-7B.

    Used for initial query classification into L1/L2/L3 levels.
    """

    SYSTEM_PROMPT = """你是一个意图分类专家。根据用户问题，判断其复杂度等级：

L1 (快速): 简单事实查询，如"谁"、"在哪里"、"有多少"等
L2 (结构化): 需要逻辑分析或对比的问题，如"为什么"、"优缺点"、"对比A和B"等
L3 (深度): 开放式总结或全局评估类问题

只输出一个数字：1、2 或 3。"""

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
        """Classify the query into L1/L2/L3."""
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
        """Return cumulative router model usage statistics."""
        requests = self._stats["requests"]
        snapshot = dict(self._stats)
        snapshot["avg_latency_ms"] = (
            self._stats["total_latency_ms"] / requests if requests > 0 else 0.0
        )
        return snapshot

    def classify(self, query: str) -> int:
        """
        Classify query into L1 (1), L2 (2), or L3 (3).

        Returns:
            Integer level: 1, 2, or 3
        """
        response = self.generate(
            prompt=query,
            system_prompt=self.SYSTEM_PROMPT,
            _observability_operation="classify_query",
        )

        try:
            # Extract first character and convert to int
            content = response.content.strip()
            level = int(content[0])
            if level not in (1, 2, 3):
                return 2  # Default to L2
            return level
        except (ValueError, IndexError):
            return 2  # Default to L2 on parse error
