# ARKS 优化常见问题 & 诊断清单

## 🔍 日志诊断：为什么我的查询这么慢？

### 快速诊断步骤

1. **查看总耗时分解**
   ```json
   {
     "round_latency_ms": 33356,  // 总时间
     // 拆分：
     // - STEP.latency_ms 数组中的每一项
   }
   ```
   
   **诊断**：找 `SEARCH_RESULT` 事件中最大的latency_ms
   - 如果 L2 > 20s → 问题在L2搜索（参见优化方案1）
   - 如果 LLM 调用多 → 问题在query expansion（参见优化方案3）
   - 如果 后续查询stopped_early → 问题在预算分配（参见优化方案2）

2. **检查有效结果率**
   ```json
   {
     "results": 6,       // 总结果数
     "valid_results": 2  // 有效结果数
   }
   // 有效率 = 2/6 = 33% (应该 >70%)
   ```
   
   **诊断**：
   - 如果有效率 < 50% → 检索质量差（参见优化方案4）
   - 查看 SEARCH_RESULT 事件中的 `quality_score` 字段

3. **检查预算问题**
   ```json
   {
     "round_budget": "$0.0180",
     "round_cost": "$0.062",  // 超了！
     "remaining_budget": 0.0    // 断路了
   }
   ```
   
   **诊断**：
   - output_data.cost > round_budget → 紧急调整预算（参见优化方案2）
   - 查看是否有后续查询被 `stopped_early` 停止

---

## ❓ 常见问题解答

### Q1: L2搜索为什么这么慢（33秒）？

**根本原因**：递归树遍历中的LLM调用堆积
```
深度 0: root → select_child() [LLM调用] + generate()  [LLM调用]        ← 2-3秒
深度 1: child → select_child() [LLM调用] + generate()  [LLM调用]        ← 2-3秒
深度 2: child → select_child() [LLM调用] + generate()  [LLM调用]        ← 2-3秒
...
合计：每层都有 2个 LLM调用 × 网络延迟 → 数秒起步 
```

**快速修复**：
```python
# 修改 L2TreeWalkStrategy.__init__()
class L2TreeWalkStrategy:
    def __init__(self, ..., max_depth: int = 3):  # ← 改这里（原:10）
        self._max_depth = max_depth  # 从10改为3
```

**预期效果**：33s → 8-10s

---

### Q2: 为什么后续查询都是 `stopped_early`？

**根本原因**：预算耗尽
```
总预算: $0.02
├─ L1搜索: $0.014 消耗
├─ L2搜索: $0.048 消耗（超预算！）
└─ 剩余: -$0.028 （破产）
   └─ 后续3个完全停止
```

**快速修复**：增加预算或改进预算分配
```python
# 在 arks/main.py 或 API 入口修改：
total_budget = 0.05  # 从 0.02 改为 0.05
```

**更好方案**：实施智能预算分配（参见优化方案2）

---

### Q3: 为什么有效结果只有33%（2/6）？

**根本原因**：Query expansion生成的查询质量差

查看日志中的 SEARCH_RESULT 事件：
```json
// 好的扩展查询
{
  "query": "这本书第7章讲了什么内容？",
  "quality_score": 1.0,  ✓ 高分
  "cost": "$0.014458"
}

// 坏的扩展查询
{
  "query": "第7章 主要内容概述",
  "quality_score": 0.0,  ✗ 低分！
  "issues": ["stopped_early"]
}
```

**原因**：自动扩展的"第7章 主要内容概述"太宽泛，可能没有搜索到相关内容

**快速修复**：改进expansion提示词
```python
# 修改 arks/retrieval/query_rewriter.py expand() 方法的 prompt
# 从：「请生成 2-4 个相关的搜索查询」
# 改为：「生成与原问题高度相似的变体，80%相似度以上」
```

---

### Q4: 缓存为什么一直是 miss (cache_hit: false)？

**根因分析**：
```json
{
  "cache_hit": false,
  "query": "这本书第7章讲了什么内容？"
}
```

可能原因：
1. **第一次查询** → 自然miss（正常）
2. **查询变体** → "这本书第7章讲什么？" vs "这本书第7章讲了什么内容？"
   - 当前cache用精确匹配，会miss相似查询
3. **缓存预热不足** → 没有批量预加载热查询

**快速修复**：添加 semantic similarity cache（参见优化方案5）

---

### Q5: 应该先优化什么？

**按ROI排序**：

| 顺序 | 优化 | ROI | 难度 | 时间 |
|-----|------|-----|------|------|
| 1 | 改 max_depth=3 | 🟢 4倍加速 | 低 | 5min |
| 2 | 增加预算到$0.05 | 🟢 解除断路 | 低 | 1min |
| 3 | 改expansion提示词 | 🟡 33%→50% | 低 | 15min |
| 4 | 实施智能预算 | 🟡 减成本30% | 中 | 2h |
| 5 | semantic cache | 🟠 30%缓存命中 | 中 | 1h |

**建议**：先做前3个（30分钟，快速获得4倍加速）

---

## 📊 监测这些关键指标

### 设置告警

当发现以下指标时，需要立即优化：

```python
# 在 arks/control/loop.py 添加监控检查

class PerformanceWatcher:
    ALARM_THRESHOLDS = {
        "l2_latency_ms": 10000,      # L2超过10秒 → 告警
        "round_cost": 0.04,           # 单轮超过$0.04 → 告警
        "valid_result_rate": 0.5,     # 有效率<50% → 告警
        "stopped_early_count": 2,     # 有2个以上stopped_early → 告警
        "cache_miss_rate": 0.8,       # 缓存命中<20% → 告警
    }
    
    def check_alarms(self, round_metrics):
        if round_metrics["l2_latency_ms"] > self.ALARM_THRESHOLDS["l2_latency_ms"]:
            logger.warning("⚠️  L2搜索过慢，检查max_depth参数")
        
        if round_metrics["round_cost"] > self.ALARM_THRESHOLDS["round_cost"]:
            logger.warning("⚠️  预算超支，考虑增加或改进预算分配")
        
        # ... 其他告警
```

### 日志中监控

每次查询结束后看这些字段：
```json
{
  "total_latency_ms": 3000,     // 目标 < 3000
  "estimated_cost": 0.02,       // 目标 < 0.03
  "quality_score": 0.9,         // 目标 > 0.8
  "valid_results": 4,           // 目标 > 3
  "cache_hit": true,            // 目标 hitrate > 30%
  "first_round_hit": true,      // 目标 true (一次就对)
}
```

---

## 🧪 验证优化效果

### 测试用例

```python
# test_performance.py

import time
from arks.control.loop import MainLoop

# 测试查询
test_queries = [
    "这本书第7章讲了什么内容？",          # 书籍查询
    "最近的经济政策有哪些？",            # 时政查询
    "如何学习机器学习？",                # HOW查询
]

for query in test_queries:
    start = time.time()
    response = loop.run(query)
    elapsed = time.time() - start
    
    print(f"Query: {query}")
    print(f"Time: {elapsed:.1f}s (target: <3s)")
    print(f"Cost: ${response.metrics.estimated_cost:.4f} (target: <$0.03)")
    print(f"Quality: {response.metrics.quality_score:.1%} (target: >80%)")
    print(f"Valid Results: {response.metrics.valid_results} (target: >3)")
    print()
```

### 性能测试框架

```bash
# 安装测试工具
pip install pytest-benchmark memory-profiler

# 运行性能测试
pytest tests/performance/test_optimization.py --benchmark-only

# 监控内存和CPU
python -m memory_profiler test_memory.py
```

---

## 💡 优化后的预期性能

```
┌─────────────────────────────────────────────────────┐
│           BEFORE vs AFTER 优化                      │
├────────────────────┬───────────────┬────────────────┤
│ 指标               │ 优化前        │ 优化后          │
├────────────────────┼───────────────┼────────────────┤
│ 总耗时             │ 33.4s         │ 2-3s ⚡        │
│ L2搜索时间         │ 33.3s         │ 1-2s           │
│ 有效结果率         │ 33%           │ 70-80%         │
│ 预算成本           │ $0.063        │ $0.025-0.03    │
│ 缓存命中率         │ 0%            │ 30-40%         │
│ LLM调用次数        │ 10+           │ 3-4            │
├────────────────────┼───────────────┼────────────────┤
│ 用户体验           │ 不可用        │ 实时响应 ✓      │
│ 成本效率           │ 差            │ 优 ✓           │
└────────────────────┴───────────────┴────────────────┘
```

---

## 🚀 长期改进路线图

**Phase 1 (即时，本周)**
- [ ] max_depth 改为 3
- [ ] 预算改为 $0.05
- [ ] 改进expansion提示词

**Phase 2 (短期，2周)**
- [ ] 实施智能预算分配
- [ ] 添加semantic similarity cache
- [ ] 监控系统告警

**Phase 3 (中期，1月)**
- [ ] L2搜索批并行化
- [ ] BM25参数中文优化
- [ ] 热查询预缓存

**Phase 4 (长期，3月)**
- [ ] 多策略的动态选择
- [ ] 用户行为学习
- [ ] 模型推理加速（KV cache等）
