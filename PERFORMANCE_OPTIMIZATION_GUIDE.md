# ARKS 性能优化指南

## 📈 性能基线问题

| 问题 | 数据 | 影响 |
|-----|-----|------|
| 总耗时 | 33.4s | 🔴 严重，系统不可用 |
| L2搜索延迟 | 33.3s | 最大瓶颈 |
| 有效结果率 | 33% (2/6) | 🟡 中等，query expansion低效 |
| 预算断路 | $0.02➜$0.062 | 导致后续查询全部停止 |
| 缓存命中率 | 0% | LRU缓存未命中 |

---

## 🎯 优化优先级方案

### **方案1：L2搜索并行化 [优先级: P0/高效收益]**

**问题根源**：[arks/executor/l2_strategy.py](arks/executor/l2_strategy.py) 的递归树遍历串行调用两个LLM：
```python
# 现状：每层深度都做
selected_id, select_response = self._executor.select_child_with_response(...)  # LLM call 1
response = self._executor.generate_with_context_response(...)                   # LLM call 2
```

**优化策略**：
```python
# 改进方案1：批量获取候选项的相关性评分，一次LLM调用替代递归
def _walk_batch(self, query: str, nodes: List[Node], depth: int):
    """一次LLM批评分多个候选，避免递归调用堆积"""
    # 1. 一次性score所有children，不是递归逐个select
    all_children = [self._store.get_children(n.id) for n in nodes]
    flat_children = [c for children in all_children for c in children]
    
    # 2. 单次LLM评分所有候选
    scores = self._executor.batch_score_children(query, flat_children)  # 1个LLM call
    
    # 3. 选最高分并直接提取答案（不继续递归）
    best_child = max(flat_children, key=lambda c: scores[c.id])
    if best_child.content:
        return self._executor.generate_with_context_response(query, [best_child.content])

# 预期收益: 从33.3s → 8-10s（减少90%的LLM调用次数）
```

**实施步骤**：
1. 在 [arks/models/deepseek_v3.py](arks/models/deepseek_v3.py) 添加 `batch_score_children()` 方法
2. 修改 `_walk()` 改为非递归的batch评分
3. 添加depth-based early-stop（e.g. depth ≥ 3时直接提取内容）

---

### **方案2：智能预算分配 [优先级: P0/解决停止问题]**

**问题**：$0.02预算无法承载L1($0.014) + L2($0.048) 的两个策略

[arks/policy/budget_allocator.py](arks/policy/budget_allocator.py) 中的预算分配过紧：

```python
# 当前逻辑推测：
# 总预算 $0.02 → round_budget = $0.018 (假设90%用于当前轮)
# L1消耗 $0.014 → 剩余 $0.004（不足以运行L2）
```

**改进方案**：
```python
# 1. 动态预算：根据当前质量分数调整
class SmartBudgetAllocator:
    def allocate(self, current_quality, strategies, total_budget):
        if current_quality >= 0.8:  # 高质量则少分配预算
            strategy_budget = {L1: 0.006, L2: 0.004}
        elif current_quality >= 0.5:  # 中等质量正常分配
            strategy_budget = {L1: 0.008, L2: 0.008}
        else:  # 低质量加大预算
            strategy_budget = {L1: 0.010, L2: 0.015}

# 2. 预算预调整：第一轮后评估是否能尝试L2
#    如果L1已经得分>0.8，跳过L2
if quality_score > 0.8:
    skip_l2 = True  # 避免不必要的预算消耗

# 预期收益: 避免后续查询被stopped_early，节省20-30%成本
```

**实施步骤**：
1. 修改 [arks/policy/budget_allocator.py](arks/policy/budget_allocator.py) 的 `allocate()` 方法
2. 在 [arks/control/loop.py](arks/control/loop.py) 中添加quality-aware的策略跳过逻辑
3. 设置最小预算阈值，低于阈值的策略直接不执行

---

### **方案3：Query Expansion质量优化 [优先级: P1/提升有效率]**

**问题**：3个扩展查询中，后2个质量很差（quality_score = 0.0）

[arks/retrieval/query_rewriter.py](arks/retrieval/query_rewriter.py#L36-L60)：
```python
def expand(self, query: str) -> List[str]:
    # 很有可能LLM expansion太宽泛
    # 对中文查询"这本书第7章讲了什么内容？"的扩展可能不合理
    prompt = f"请生成 2-4 个相关的搜索查询"  # ← 太通用的指示
```

**改进方案**：
```python
# 1. 特定领域的expansion提示
def expand_with_context(self, query: str, query_type: str = None):
    if "第" in query and "章" in query:  # 检测书籍章节查询
        prompt = """问题：{query}
        
这是关于书籍特定章节的问题。生成的查询应该包括：
1. 章节标题或关键概念
2. 章节中的主要议题/案例
3. 与相邻章节的关联

输出JSON: ["查询1", ...]"""
    
    # 2. 限制扩展数量，优先质量
    expanded = [query]  # 始终包原始查询
    if quality_score < 0.5:  # 只在需要时扩展
        expanded += [llm生成的最多2个高相关查询]
    return expanded

# 预期收益: 从33%有效率 → 70%+有效率
```

**实施步骤**：
1. 修改 `expand()` 的提示词，添加查询类型检测
2. 添加扩展前的有效性检查（避免生成噪声查询）
3. 在 [arks/retrieval/hybrid_retriever.py](arks/retrieval/hybrid_retriever.py) 添加 `retrieve_with_quality_threshold()`，过滤低分扩展

---

### **方案4：混合检索优化 [优先级: P2/中期改进]**

**问题**：BM25 + TF-IDF + RRF 的融合可能不最优

[arks/retrieval/hybrid_retriever.py](arks/retrieval/hybrid_retriever.py#L65-L100) 中的相关性计算：
```python
# 当前: RRF fusion with k=50
# score = Σ 1/(k + rank_i)
```

**改进方案**：
```python
# 1. 为中文加权BM25参数
class ChineseBM25:
    def __init__(self):
        self.b = 0.5  # 减少字段长度影响（中文document可能很长）
        self.k1 = 1.2  # 降低词频饱和点
        
# 2. 动态RRF参数（基于检索源数量）
def hybrid_retrieve(self, query: str, top_k: int = 10):
    bm25_results = self._bm25_search(query, top_k*2)
    semantic_results = self._semantic_search(query, top_k*2)
    
    # 如果某个源没有结果，动态调整rrf_k
    if not semantic_results:
        rrf_k = 60  # 提高BM25的权重
    else:
        rrf_k = 50  # 均衡融合
    
    return self._rrf_fusion(bm25_results, semantic_results, k=rrf_k)

# 预期收益: 检索精准度提升10-15%
```

**实施步骤**：
1. 检查 [arks/index/json_store.py](arks/index/json_store.py) 的BM25参数配置
2. 添加中文特化的分词器参数
3. 实现动态RRF参数选择

---

### **方案5：缓存策略 [优先级: P2/长期收益]**

**问题**：Query expansion、树导航选择、LLM评分都有缓存，但都miss了

**改进方案**：
```python
# 1. 扩展缓存键设计（当前可能太严格）
# 改为 semantic similarity matching 而非exact hash
class SemanticQueryCache:
    def __init__(self):
        self._embeddings = {}
        self._cache = {}
    
    def get(self, query: str):
        query_emb = self._embed(query)
        # 查找相似度>0.9的cached query
        for cached_q, cached_result in self._cache.items():
            if cosine_similarity(query_emb, self._embeddings[cached_q]) > 0.9:
                return cached_result  # cache hit
        return None

# 2. 预缓存热查询（如果有log分析）
# 从历史日志找高频查询，预先缓存结果

# 预期收益: 缓存命中率从0% → 30-50%，响应时间减半
```

---

## 📋 优化实施顺序

| 顺序 | 优化 | 预期收益 | 实施难度 | 时间投入 |
|-----|------|--------|--------|--------|
| **1** | 方案2（预算）| 解除停止问题 | 低 | 2h |
| **2** | 方案1（L2并行）| 33s → 8s ⚡ | 中 | 4h |
| **3** | 方案3（Expansion）| 33% → 70%有效率 | 中 | 3h |
| **4** | 方案4（检索） | +10-15%精准度 | 中 | 3h |
| **5** | 方案5（缓存） | 30-50%缓存命中 | 低 | 2h |

**预期总收益**: 33.4s → 2-3s (88%减速)，成本减半，有效率翻倍

---

## 🔍 验证指标

实施后需要监控这些指标（在日志中添加）：

```json
{
  "metrics": {
    "total_latency_ms": "TARGET: < 3000ms",
    "l2_latency_ms": "TARGET: < 1000ms",
    "valid_result_rate": "TARGET: > 70%",
    "cache_hit_rate": "TARGET: > 30%",
    "estimated_cost": "TARGET: < $0.03",
    "llm_call_count": "TARGET: < 5"
  }
}
```

---

## 📌 快速检查清单

- [ ] 确认L2搜索在 `select_child_with_response()` 处的延迟
- [ ] 分析预算分配在 `BudgetAllocator.allocate()` 的逻辑
- [ ] 测试新的expansion提示词效果
- [ ] 比较RRF vs. 其他融合方法
- [ ] 监控缓存命中率变化
