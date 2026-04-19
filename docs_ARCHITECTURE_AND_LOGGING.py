"""ARKS 系统整体设计、数据流和日志配置指南。"""

# ============================================================================
# 1. 整体架构设计
# ============================================================================

"""
┌─────────┬──────────────────────────────────────────────────────────┐
│ Query   │  用户输入查询                                              │
└─────────┴──────────────────────────┬───────────────────────────────┘
                                     │
    ┌────────────────────────────────▼──────────────────────────────┐
    │ Query Understanding & Planning                                 │
    ├────────────────────────────────────────────────────────────┤
    │ • QueryRewriter: 查询扩展、分解                               │
    │ • StrategyPlanner: 决定L1/L2/L3策略                          │
    │ • BudgetAllocator: 分配各路径成本预算                      │
    └────────────────────────────────┬────────────────────────────┘
                                     │
    ┌────────────────────────────────▼──────────────────────────────┐
    │ Parallel Multi-Path Search (ParallelSearchEngine)            │
    ├────────────────────────────────────────────────────────────┤
    │ 并发执行N个SearchPath，每个SearchPath:                       │
    │                                                              │
    │  ┌─ Path 1: L1 Vector Search (L1VectorStrategy)             │
    │  │  └─ HybridRetriever: BM25 + Semantic RRF              │
    │  │     ├─ BM25Retriever._tokenize_text() [分词优化]      │
    │  │     ├─ SentenceEmbeddingRetriever._build_text() [截断优化]│
    │  │     └─ RRF Fusion (rrf_k=60)                          │
    │  │  └─ LLM Answer Generation                              │
    │  │                                                         │
    │  ├─ Path 2: L2 Tree Navigation (L2TreeWalkStrategy)       │
    │  │  └─ IndexStore.get_root_nodes()                       │
    │  │  └─ Recursive tree walk with LLM guidance             │
    │  │                                                         │
    │  └─ Path 3: L3 Beam Search (L3MultiPathStrategy)          │
    │     └─ Multi-depth exploration with quality scores       │
    │                                                              │
    │  Every path emits:                                          │
    │  • RetrievalEvent (检索统计)                                │
    │  • GenerationEvent (LLM调用统计)                            │
    │  • SearchPathEvent (路径执行详情)                           │
    └────────────────────────────────┬────────────────────────────┘
                                     │
    ┌────────────────────────────────▼──────────────────────────────┐
    │ Results Synthesis (AnswerSelector)                            │
    ├────────────────────────────────────────────────────────────┤
    │ • QualityEvaluator: 评估答案质量                              │
    │ • CompetitionResult: Rank候选答案                             │
    │ • 发出 QueryCompletedEvent                                   │
    └────────────────────────────────┬────────────────────────────┘
                                     │
    ┌────────────────────────────────▼──────────────────────────────┐
    │ Observability & Metrics                                       │
    ├────────────────────────────────────────────────────────────┤
    │ • MetricsCollector: 收集所有事件                              │
    │ • JSONLMetricsSink: 持久化到JSONL                            │
    │ • InMemoryMetricsSink: 内存收集用于调试                     │
    └────────────────────────────────┬────────────────────────────┘
                                     │
                           ┌─────────▼─────────┐
                           │  Final Answer     │
                           └───────────────────┘
"""

# ============================================================================
# 2. 核心数据流
# ============================================================================

"""
用户查询: "What is machine learning?"

Step 1: Query Understanding
  ├─ QueryRewriter.expand()
  │  └─ Input: "What is machine learning?"
  │  └─ Output: ["What is machine learning?", "Definition of ML", "ML concepts"]
  │
  └─ StrategyPlanner.plan()
     └─ Classify query complexity → Returns [L1, L2] (use L1 primary, L2 backup)

Step 2: Parallel Search Launch
  ├─ Path1 (L1 Vector): BM25 + Semantic Hybrid Search
  │  ├─ HybridRetriever.retrieve(query, top_k=10)
  │  │  ├─ BM25Retriever._build_search_text(node)  [优化: title 1x]
  │  │  │  └─ Tokenize with _tokenize_text()
  │  │  │     └─ Merge BM25 results
  │  │  │
  │  │  ├─ SentenceEmbeddingRetriever._build_text(node)  [优化: content smart truncation]
  │  │  │  └─ Encode with BGE-large (1024 dims)
  │  │  │     └─ Merge embedding results
  │  │  │
  │  │  └─ RRF Fusion: Combine BM25 + embedding scores
  │  │
  │  └─ L1VectorStrategy: Top-5 nodes → LLM generation
  │     └─ GenerationEvent emitted
  │
  ├─ Path2 (L2 Tree): Single-path navigation
  │  ├─ Get root nodes
  │  └─ LLM: Select best child at each level
  │     └─ GenerationEvent emitted
  │
  └─ Path3 (L3 Beam): Multi-depth exploration
     └─ Beam search with quality evaluation
        └─ GenerationEvent emitted

Step 3: Results Aggregation
  └─ AnswerSelector: Rank 3 results by quality
     ├─ Faithfulness evaluation
     ├─ Completeness evaluation
     └─ Final ranking
        └─ QueryCompletedEvent emitted

Step 4: Metrics Collection
  └─ MetricsCollector receives all events:
     ├─ RetrievalEvent (BM25, embedding stats)
     ├─ GenerationEvent (token usage, cost)
     ├─ SearchPathEvent (path details)
     └─ QueryCompletedEvent (final metrics)
        └─ JSONLMetricsSink appends to results.jsonl
"""

# ============================================================================
# 3. 现有日志系统 (arks/utils/tracing.py)
# ============================================================================

"""
已实现的日志基础设施：

✅ StructuredLogger 类
   - 自动trace_id注入（从contextvars）
   - 支持debug(), info(), warning(), error()
   - 自动格式化KV参数

✅ TraceContext
   - Context variable: _current_trace_id
   - generate_trace_id() 创建唯一ID
   - set_trace_id() / get_trace_id() / clear_trace_id()

✅ 集成点
   - arks/control/loop.py: RoundCompletedEvent 中使用
   - arks/search/parallel_engine.py: SearchPath执行时set/clear
   - arks/retrieval/hybrid_retriever.py: Potential logging points

⚠️ 当前状态
   - 日志系统已实现但大多数组件未激活
   - 主要使用 print() 输出，而非 logger
   - 日志级别默认为DEBUG但无console handler配置
"""

# ============================================================================
# 4. 现有observability/metrics系统
# ============================================================================

"""
✅ MetricsCollector (arks/observability/collector.py)
   - emit(event): 发送单个事件到所有sinks
   - extend(events): 批量发送
   - trace_usage(trace_id): 查询某trace的成本

✅ Event Types (arks/observability/events.py)
   - RetrievalEvent: BM25结果数、embedding结果数、耗时
   - GenerationEvent: token使用、成本估算
   - SearchPathEvent: 路径执行详情
   - QueryCompletedEvent: 最终答案和质量评分
   - RoundCompletedEvent: 单轮执行统计
   - IndexHealthEvent: 索引健康状态

✅ Sinks (arks/observability/sinks.py)
   - InMemoryMetricsSink: 内存收集
   - JSONLMetricsSink(path): 写入JSONL文件（❌ 目前未被激活）

✅ 如何查看指标
   location: benchmarks/results/bilingual_public_baseline_*.json
   每行是一个event的JSON
"""

# ============================================================================
# 5. 日志启用指南
# ============================================================================

"""
要启用完整的日志和metrics记录，需要：

A. 启用Structured Logging (选项1: 简单)
   ──────────────────────────────────────

   在入口脚本（如 examples/pdf_qa_example.py 或 run_public_baseline.py）中添加：

   ```python
   from arks.utils.tracing import configure_logging
   
   # 在主函数开始处
   configure_logging(level="DEBUG")  # 可选: INFO, WARNING, ERROR
   ```

   这会：
   - 设置root logger到DEBUG级别
   - 捕获所有StructuredLogger的输出
   - 输出到 stderr (console)

B. 启用Metrics到JSONL (选项2: 推荐用于分析)
   ─────────────────────────────────────────

   在创建ParallelSearchEngine或使用MetricsCollector时：

   ```python
   from arks.observability import MetricsCollector, JSONLMetricsSink, InMemoryMetricsSink
   
   # 创建sinks
   json_sink = JSONLMetricsSink("logs/arks_metrics.jsonl")
   memory_sink = InMemoryMetricsSink()
   
   # 创建collector
   collector = MetricsCollector(sinks=[json_sink, memory_sink])
   
   # 注入到搜索引擎
   search_engine = ParallelSearchEngine(
       ...,
       collector=collector  # 如果支持此参数
   )
   ```

   这会：
   - 自动记录所有events到JSONL
   - 内存中保留所有events用于调试
   - 文件可用SQL/jq分析

C. 整合日志 + Metrics (选项3: 完整)
   ────────────────────────────────

   修改 benchmarks/run_public_baseline.py 中的 async_main()：

   ```python
   from arks.utils.tracing import configure_logging
   from arks.observability import MetricsCollector, JSONLMetricsSink
   
   async def async_main() -> None:
       # 启用日志
       configure_logging(level="INFO")  # INFO对生产环保较好
       
       # 创建metrics收集
       metrics_dir = Path("logs") / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
       metrics_dir.mkdir(parents=True, exist_ok=True)
       json_sink = JSONLMetricsSink(str(metrics_dir / "metrics.jsonl"))
       collector = MetricsCollector(sinks=[json_sink])
       
       # Rest of implementation...
   ```
"""

# ============================================================================
# 6. 实际修改步骤
# ============================================================================

"""
要在baseline_system.py中启用日志和metrics：

修改 run_public_baseline.py 的 async_main() 函数：

位置：第450-470行 (async def async_main())

添加日志初始化：

```python
async def async_main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    
    # 新增：启用日志
    from arks.utils.tracing import configure_logging
    configure_logging(level="INFO")
    
    # 新增：设置metrics
    from arks.observability import MetricsCollector, JSONLMetricsSink
    from pathlib import Path
    from datetime import datetime
    
    metrics_dir = Path(args.output) / datetime.now().strftime("logs_%Y%m%d_%H%M%S")
    metrics_dir.mkdir(parents=True, exist_ok=True)
    json_sink = JSONLMetricsSink(str(metrics_dir / "metrics.jsonl"))
    collector = MetricsCollector(sinks=[json_sink])
    
    # 现有代码继续...
    if args.seed is not None:
        random.seed(args.seed)
    
    runner = BenchmarkRunner()
    # ... 继续原有逻辑
```
"""

# ============================================================================
# 7. 查看日志和metrics
# ============================================================================

"""
运行后查看日志：

1. 实时日志 (如果启用了console handler)
   直接在终端查看stdout/stderr

2. Metrics JSONL (用于离线分析)
   文件位置: benchmarks/results/logs_*/metrics.jsonl
   
   查看内容:
   ```bash
   tail -10 benchmarks/results/logs_20260329_*/metrics.jsonl
   jq . < benchmarks/results/logs_20260329_*/metrics.jsonl
   ```

3. 分析metrics
   ```python
   import json
   from pathlib import Path
   
   metrics_file = Path("benchmarks/results/logs_20260329_120000/metrics.jsonl")
   events = [json.loads(line) for line in metrics_file.read_text().strip().split('\n')]
   
   # 统计RetrievalEvent
   retrieval_events = [e for e in events if e.get('event_type') == 'retrieval']
   total_bm25 = sum(e.get('bm25_results', 0) for e in retrieval_events)
   total_embedding = sum(e.get('embedding_results', 0) for e in retrieval_events)
   
   print(f"Total BM25 results: {total_bm25}")
   print(f"Total Embedding results: {total_embedding}")
   
   # 成本分析
   generation_events = [e for e in events if e.get('event_type') == 'generation']
   total_cost = sum(e.get('estimated_cost', 0) for e in generation_events)
   total_tokens = sum(e.get('total_tokens', 0) for e in generation_events)
   
   print(f"Total tokens: {total_tokens}")
   print(f"Estimated cost: ${total_cost:.4f}")
   ```
"""

# ============================================================================
# 8. 关键数据流总结
# ============================================================================

"""
数据流三大层面：

1. QUERY LAYER (查询理解)
   Query → QueryRewriter → StrategyPlanner → Strategy Plan
   └─ 决策：用哪个L1/L2/L3组合
   └─ 输出：SearchPath[]

2. EXECUTION LAYER (并行搜索)
   SearchPath[] → (并发) → L1/L2/L3Strategy → SearchResult[]
   └─ BM25分词优化 ✅
   └─ Embedding文本截断优化 ✅
   └─ RRF融合
   └─ 输出：GenerationEvent + SearchPathEvent

3. SYNTHESIS LAYER (结果合成)
   SearchResult[] → QualityEvaluator → AnswerSelector → Final Answer
   └─ 输出：QueryCompletedEvent

4. OBSERVABILITY LAYER (贯穿全程)
   Events → MetricsCollector → JSONLMetricsSink → Metrics JSONL
   └─ 可离线分析性能、成本、召回率等
"""

print(__doc__)
