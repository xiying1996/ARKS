"""
Quick-win优化实现示例

这个文件包含可以立即应用的改进代码片段。
按优先级实施可以快速获得性能提升。
"""

# ============================================================================
# 快速优化1：智能预算分配（30分钟内可实施）
# 文件位置: arks/policy/budget_allocator.py
# ============================================================================

"""改进的预算分配器"""

class SmartBudgetAllocator:
    """根据当前质量动态分配预算"""
    
    def allocate_smart(
        self, 
        current_quality: float,
        strategies: list,
        total_budget: float,
        attempt: int = 1
    ) -> dict:
        \"\"\"
        动态预算分配
        
        Args:
            current_quality: 当前答案质量评分 (0-1)
            strategies: 要执行的策略列表 [L1, L2, ...]
            total_budget: 总预算
            attempt: 当前是第几次尝试
        
        Returns:
            {L1: budget1, L2: budget2, ...}
        \"\"\"
        
        # 根据质量调整预算比例
        if current_quality >= 0.85:
            # 答案已很好，后续策略分配少
            budget_ratios = {"L1": 0.5, "L2": 0.3, "L3": 0.2}
        elif current_quality >= 0.60:
            # 答案中等，均衡分配
            budget_ratios = {"L1": 0.4, "L2": 0.4, "L3": 0.2}
        else:
            # 答案差，优先L2/L3
            budget_ratios = {"L1": 0.3, "L2": 0.5, "L3": 0.2}
        
        # 根据尝试次数递减预算（避免无限重试）
        decay_factor = 1.0 / (1.0 + 0.3 * attempt)
        
        allocation = {}
        for strategy in strategies:
            ratio = budget_ratios.get(strategy.name, 0.33)
            allocation[strategy] = total_budget * ratio * decay_factor
        
        return allocation


# ============================================================================
# 快速优化2：L2搜索缩短（改进select_child逻辑）
# 文件位置: arks/executor/l2_strategy.py
# ============================================================================

"""改进的L2搜索：两个优化"""

# 优化1：设置最大深度限制，避免过深递归
class L2TreeWalkStrategyOptimized:
    
    def __init__(self, index_store, executor_client, max_depth: int = 3):
        # 关键：减少max_depth从10到3
        # 中国书籍的索引树通常3-4层就能到达内容节点
        self._max_depth = max_depth
        self._store = index_store
        self._executor = executor_client
    
    # 优化2：在发现内容后立即返回，不继续递归
    def _walk(self, query: str, nodes, depth: int):
        \"\"\"改进：提前退出条件\"\"\"
        
        # 条件1：深度限制
        if depth >= self._max_depth:
            return self._fallback_answer(query, nodes)
        
        # 条件2：找到足够好的内容就返回
        content_nodes = [n for n in nodes if n.content]
        if len(content_nodes) >= 2:  # 找到多个内容源就够了
            contexts = [n.content for n in content_nodes[:3]]  # 最多用3个
            response = self._executor.generate_with_context_response(query, contexts)
            return ExecutionResult(
                answer=response.content,
                contexts=contexts,
                level_used=QueryLevel.L2,
                nodes=content_nodes[:3],
                tokens_used=response.total_tokens,
                latency_ms=response.latency_ms,
            )
        
        # 条件3：某些节点已经有足够内容，不必继续深度挖掘
        if any(len(n.summary) > 500 for n in nodes):  # summary已经很详细
            return self._fallback_answer(query, nodes)
        
        # 继续递归...（原有逻辑）


# ============================================================================
# 快速优化3：Query Expansion质量优化
# 文件位置: arks/retrieval/query_rewriter.py
# ============================================================================

"""改进的Query Expansion：只在需要时扩展"""

class QueryRewriterOptimized:
    
    def expand_smart(self, query: str, quality_threshold: float = 0.5) -> list:
        \"\"\"
        智能expansion：
        1. 如果查询已经很清晰，不扩展
        2. 如果是特定类型查询，使用特化提示词
        \"\"\"
        
        # 第1步：检查查询是否需要扩展
        if self._is_clear_query(query):
            return [query]  # 清晰查询就不扩展
        
        # 第2步：根据查询类型选择扩展策略
        if "第" in query and "章" in query:
            # 书籍章节查询
            expansion_prompt = self._get_chapter_expansion_prompt(query)
        elif "多少" in query or "怎样" in query:
            # HOW/HOW_MUCH查询
            expansion_prompt = self._get_howmuch_expansion_prompt(query)
        else:
            # 默认扩展
            expansion_prompt = self._get_default_expansion_prompt(query)
        
        # 第3步：LLM生成扩展
        response = self._llm.generate(expansion_prompt)
        try:
            queries = json.loads(response.content)
        except:
            queries = [query]
        
        # 第4步：质量过滤（避免噪声扩展）
        filtered = [q for q in queries 
                   if self._similarity_with_original(q, query) > 0.5]  # 保持与原查询相似性
        
        return filtered if filtered else [query]
    
    def _is_clear_query(self, query: str) -> bool:
        \"\"\"判断查询是否足够清晰（不需要扩展）\"\"\"
        # 清晰度评分
        clarity_score = 0.0
        
        # 指标1：包含特定数字/名词
        if any(c.isdigit() for c in query):
            clarity_score += 0.3
        
        # 指标2：查询长度（过长通常更具体）
        if len(query) > 15:
            clarity_score += 0.3
        
        # 指标3：问号数量（单问题比多问题清晰）
        if query.count("？") <= 1:
            clarity_score += 0.4
        
        return clarity_score > 0.6
    
    def _get_chapter_expansion_prompt(self, query: str) -> str:
        \"\"\"书籍章节查询的特化提示\"\"\"
        return f\"\"\"原问题: {query}

这是关于书籍章节的问题。请生成2个补充查询，覆盖：
1. 章节关键概念或核心议题
2. 章节中的具体案例或数据

返回JSON: [\"查询1\", \"查询2\"]\"\"\"
    
    # ... 其他辅助方法


# ============================================================================
# 快速优化4：缓存命中率提升
# 文件位置: arks/retrieval/query_rewriter.py 补充
# ============================================================================

"""改进的缓存策略"""

from difflib import SequenceMatcher

class QueryRewriterWithBetterCache:
    
    def __init__(self, llm_client, cache_size: int = 256):
        self._llm = llm_client
        self._cache_size = cache_size
        # 改进：增大缓存大小 (128 -> 256)
        self._expand_cache = OrderedDict()
        self._similarity_cache = {}  # 新增：相似查询的缓存
    
    def expand(self, query: str) -> list:
        \"\"\"改进缓存逻辑\"\"\"
        
        # 策略1：精确匹配（原有）
        cache_key = self._normalize_query(query)
        if cache_key in self._expand_cache:
            return list(self._expand_cache[cache_key])
        
        # 策略2：相似查询匹配（新增）
        similar_cached = self._find_similar_in_cache(query, threshold=0.8)
        if similar_cached:
            # 找到相似缓存，跳过LLM调用
            return similar_cached
        
        # 执行LLM expansion...
        queries = self._do_expand(query)
        
        # 保存到缓存
        self._set_cached(cache_key, queries)
        return queries
    
    def _find_similar_in_cache(self, query: str, threshold: float = 0.8) -> list:
        \"\"\"在缓存中查找相似查询\"\"\"
        for cached_q, cached_result in list(self._expand_cache.items()):
            # 计算文本相似度
            similarity = SequenceMatcher(None, query, cached_q).ratio()
            if similarity > threshold:
                return list(cached_result)
        return None


# ============================================================================
# 快速优化5：监控指标添加
# 文件位置: arks/control/loop.py 补充
# ============================================================================

\"\"\"改进的监控指标\"\"\"

class MonitoringMixin:
    \"\"\"添加性能监控到主循环\"\"\"
    
    def _track_round_metrics(self, round_metrics: dict) -> None:
        \"\"\"增强的监控\"\"\"
        
        # 添加这些关键指标到日志
        important_metrics = {
            "l2_latency_breakdown": {
                "selection_ms": round_metrics.get("l2_select_ms", 0),
                "generation_ms": round_metrics.get("l2_gen_ms", 0),
                "overhead_ms": round_metrics.get("l2_overhead_ms", 0),
            },
            "budget_efficiency": {
                "spent": round_metrics.get("round_cost", 0),
                "allocated": round_metrics.get("round_budget", 0),
                "efficiency_ratio": round_metrics.get("round_cost", 0) / 
                                   max(round_metrics.get("round_budget", 1), 0.001),
            },
            "expansion_quality": {
                "total_queries": round_metrics.get("expanded_queries", 0),
                "valid_results": round_metrics.get("valid_results", 0),
                "effectiveness": round_metrics.get("valid_results", 0) / 
                               max(round_metrics.get("expanded_queries", 1), 1.0),
            },
            "cache_stats": {
                "expand_cache_hit": self._rewriter._stats.get("expand_cache_hits", 0),
                "expand_requests": self._rewriter._stats.get("expand_requests", 0),
                "hit_rate": self._rewriter._stats.get("expand_cache_hits", 0) / 
                           max(self._rewriter._stats.get("expand_requests", 1), 1.0),
            }
        }
        
        if self._collector:
            self._collector.record_metrics("optimization_metrics", important_metrics)


# ============================================================================
# 使用示例和测试
# ============================================================================

\"\"\"
测试这些优化的步骤：

1. 备份原文件：
   cp arks/executor/l2_strategy.py arks/executor/l2_strategy.py.bak
   
2. 应用改进：
   - 修改 max_depth = 3
   - 添加 _is_clear_query() 检查
   - 增加 clarity_score 判断
   
3. 运行相同查询对比：
   
   # 原版本
   time python test_query.py "这本书第7章讲了什么内容？"
   # 输出: ~33s
   
   # 改进版本
   time python test_query.py "这本书第7章讲了什么内容？"
   # 预期: ~3-5s
   
4. 监控指标变化：
   看日志中的 l2_latency_ms, cache_hit_rate, valid_results 等
\"\"\"
