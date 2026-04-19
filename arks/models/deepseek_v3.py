"""DeepSeek-V3 Executor client."""

import time
from typing import Any, Dict, List, Optional

import openai

from arks.config import ModelConfig
from arks.models.base import BaseLLMClient, LLMResponse
from arks.observability import GenerationEvent, MetricsCollector, estimate_token_cost
from arks.utils.tracing import get_trace_id


class DeepSeekV3Executor(BaseLLMClient):
    """
    Executor client using DeepSeek-V3.

    Used for answer generation, tree navigation, and answer stitching.
    """

    SYSTEM_PROMPT = """你是一个知识导航专家。根据上下文信息，回答用户问题。

要求：
1. 如果提供了检索内容，直接基于内容回答
2. 如果提供的是节点摘要列表，选择最相关的节点进行深入
3. 回答要忠实于原文，不要添加未提及的信息"""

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
        """Generate a response."""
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
        """Return cumulative model usage statistics."""
        requests = self._stats["requests"]
        snapshot = dict(self._stats)
        snapshot["avg_latency_ms"] = (
            self._stats["total_latency_ms"] / requests if requests > 0 else 0.0
        )
        return snapshot

    def generate_with_context(self, query: str, contexts: List[str]) -> str:
        """Generate answer text with retrieved context."""
        return self.generate_with_context_response(query, contexts).content

    def generate_with_context_response(self, query: str, contexts: List[str]) -> LLMResponse:
        """
        Generate answer with retrieved context.

        Args:
            query: User question
            contexts: List of retrieved content strings

        Returns:
            Generated answer text
        """
        context_text = "\n\n".join([f"[文档{i + 1}]\n{c}" for i, c in enumerate(contexts)])

        prompt = f"""基于以下文档回答问题。如果文档中没有相关信息，请说明。

文档：
{context_text}

问题：{query}

回答："""

        return self.generate(prompt, _observability_operation="generate_with_context")

    def select_child(self, query: str, children_summaries: List[dict]) -> str:
        """Select the most relevant child node ID."""
        selected_id, _response = self.select_child_with_response(query, children_summaries)
        return selected_id

    def select_child_with_response(
        self, query: str, children_summaries: List[dict]
    ) -> tuple[str, LLMResponse]:
        """
        Select the most relevant child node from summaries.

        Args:
            query: User question
            children_summaries: List of dicts with 'id', 'title', 'summary'

        Returns:
            Selected child node ID
        """
        summaries_text = "\n".join(
            [
                f"- ID: {s['id']}, Title: {s['title']}\n  Summary: {s['summary']}"
                for s in children_summaries
            ]
        )

        prompt = f"""问题：{query}

以下是子节点列表，请选择最相关的节点ID：

{summaries_text}

只输出一个节点ID，不要有其他文字。"""

        response = self.generate(prompt, _observability_operation="select_child")

        # Validate response
        selected_id = response.content.strip()
        valid_ids = {s["id"] for s in children_summaries}
        if selected_id not in valid_ids:
            # Fallback to first child
            return children_summaries[0]["id"], response
        return selected_id, response

    def score_relevance(self, query: str, text: str) -> float:
        """Score text relevance to the query."""
        score, _response = self.score_relevance_with_response(query, text)
        return score

    def score_relevance_with_response(
        self,
        query: str,
        text: str,
    ) -> tuple[float, LLMResponse]:
        """
        Score how relevant text is to query (0-1).

        Used for ranking in beam search.
        """
        prompt = f"""请评估以下文本与问题的相关性。

问题：{query}

文本：{text}

只输出一个0到1之间的小数，表示相关性程度。0表示完全不相关，1表示完全相关。"""

        response = self.generate(prompt, _observability_operation="score_relevance")
        try:
            score = float(response.content.strip())
            return max(0.0, min(1.0, score)), response
        except ValueError:
            return 0.5, response

    def synthesize(self, query: str, contents: List[str]) -> str:
        """Synthesize contents into answer text."""
        return self.synthesize_response(query, contents).content

    def synthesize_response(
        self,
        query: str,
        contents: List[str],
    ) -> LLMResponse:
        """
        Synthesize multiple contents into a coherent answer.

        Args:
            query: User question
            contents: List of content strings from different paths

        Returns:
            Synthesized answer
        """
        if not contents:
            return LLMResponse(content="抱歉，没有找到相关信息。", usage={}, latency_ms=0.0)

        if len(contents) == 1:
            return self.generate_with_context_response(query, contents)

        content_text = "\n\n".join([f"[来源{i + 1}]\n{c}" for i, c in enumerate(contents)])

        prompt = f"""请综合以下多个来源的信息，回答问题。
如果有矛盾之处，请指出并给出最可靠的答案。

来源：
{content_text}

问题：{query}

综合回答："""

        return self.generate(prompt, _observability_operation="synthesize")
