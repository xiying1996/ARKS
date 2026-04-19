"""LLM reranker for top-k reranking."""

import json
from typing import List

from arks.index.node import Node
from arks.models.base import BaseLLMClient


class LLMReranker:
    """
    LLM-based reranker.

    Reranks top-k candidates using LLM judgment.
    This is more accurate than LLM scoring all candidates.
    """

    SYSTEM_PROMPT = (
        """你是一个专业的文档检索重排序专家。你的任务是根据查询评估每个文档的相关性。

评分标准：
1. 主题相关性：文档是否涵盖查询的主题？
2. 语义匹配：文档内容是否与查询意图语义相近？
3. 信息完整性：文档是否提供足够的信息来回答查询？
4. 精确度：文档是否直接针对查询问题？

注意：
- 优先选择内容具体、证据充分的文档
- 对于模糊或泛泛而谈的文档降低排名
- 考虑查询类型（事实查询、解释性查询、对比查询等）"""
        ""
    )

    def __init__(self, llm_client: BaseLLMClient):
        self._llm = llm_client

    def rerank(self, query: str, candidates: List[Node]) -> List[Node]:
        """
        Rerank candidates by relevance to query.

        Only calls LLM on top-k candidates, not full set.
        Cost-effective and more stable than global scoring.

        Args:
            query: User query
            candidates: List of candidate nodes

        Returns:
            Reranked list of nodes
        """
        if len(candidates) <= 1:
            return candidates

        # Build comparison prompt
        prompt = f"""查询：{query}

请对以下 {len(candidates)} 个候选项进行相关性排序。
输出 JSON 数组，只包含 ID，按相关性从高到低排列：

候选项：
"""

        for i, node in enumerate(candidates, 1):
            content_preview = (
                (node.content[:200] + "...")
                if node.content and len(node.content) > 200
                else (node.content or node.summary)
            )
            prompt += f"{i}. [{node.id}] 标题：{node.title}\n   摘要：{node.summary}\n   内容预览：{content_preview}\n\n"

        prompt += """
输出格式：[id1, id2, id3, ...]

请仔细分析每个候选项，选择最相关的文档排在前面。"""

        response = self._llm.generate(
            prompt, system_prompt=self.SYSTEM_PROMPT, _observability_operation="rerank_candidates"
        )

        try:
            ordered_ids = json.loads(response.content)
        except json.JSONDecodeError:
            return candidates

        # Rebuild ordered list
        node_map = {n.id: n for n in candidates}
        reranked = []
        for node_id in ordered_ids:
            if node_id in node_map:
                reranked.append(node_map[node_id])

        # Add any missing nodes at the end
        for node in candidates:
            if node not in reranked:
                reranked.append(node)

        return reranked
