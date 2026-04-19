#!/usr/bin/env python3
"""
ARKS数据流可视化 - 展示查询如何从输入到输出的完整路径
"""

from dataclasses import dataclass
from typing import List

@dataclass
class DataFlowNode:
    name: str
    description: str
    inputs: List[str]
    outputs: List[str]
    key_files: List[str]

# ============================================================================
# 核心数据流库
# ============================================================================

DATA_FLOW = [
    DataFlowNode(
        name="Query Input",
        description="用户输入的查询字符串",
        inputs=["User query"],
        outputs=["Query text"],
        key_files=["examples/pdf_qa_example.py", "benchmarks/run_public_baseline.py"],
    ),
    
    DataFlowNode(
        name="QueryRewriter",
        description="""
        查询理解和扩展 (arks/retrieval/query_rewriter.py)
        - expand(): 生成多个查询变体以覆盖不同搜索角度
        - decompose(): 将复杂查询分解为子问题
        - rewrite(): 用同义词改写查询
        - 内置缓存避免重复LLM调用
        """,
        inputs=["Query text"],
        outputs=["Expanded queries list", "LLM tokens"],
        key_files=["arks/retrieval/query_rewriter.py"],
    ),
    
    DataFlowNode(
        name="StrategyPlanner", 
        description="""
        确定搜索策略 (arks/policy/strategy_planner.py)
        - 调用router LLM分类查询复杂度
        - 返回要使用的策略列表: [L1] 或 [L1, L2] 或 [L1, L2, L3]
        - L1: 直接向量搜索 (快速)
        - L2: 单路径树导航 (中速)
        - L3: 多路径beam搜索 (慢但全面)
        """,
        inputs=["Query text"],
        outputs=["Strategy plan (List[QueryLevel])", "LLM tokens"],
        key_files=["arks/policy/strategy_planner.py"],
    ),
    
    DataFlowNode(
        name="BudgetAllocator",
        description="""
        分配成本预算 (arks/policy/budget_allocator.py)
        - 从config读取max_budget
        - 为每个搜索路径分配预算比例
        - 动态追踪已消耗成本
        """,
        inputs=["Strategy plan", "Configuration"],
        outputs=["BudgetAllocation map"],
        key_files=["arks/policy/budget_allocator.py"],
    ),
    
    DataFlowNode(
        name="BM25Retriever",
        description="""
        词法检索 (benchmarks/baseline_system.py L125-160)
        数据流：
        1. _build_search_text(): title + summary + content [优化: title 1x而非2x]
        2. _normalize_text(): NFKC归一化 + 小写
        3. _tokenize_text(): 
           - 英文/数字：字母数字正则切分
           - CJK: 单字 + 二元组
           - 回退：split()
        4. BM25Okapi: 计算BM25分数
        5. 返回 top_k nodes
        """,
        inputs=["Query text", "Corpus (pre-indexed)"],
        outputs=["BM25 results (List[Node])"],
        key_files=["benchmarks/baseline_system.py"],
    ),
    
    DataFlowNode(
        name="SentenceEmbeddingRetriever",
        description="""
        语义检索 (benchmarks/baseline_system.py L241-275)
        数据流：
        1. _build_text(): [优化] title 1x + summary + content智能截断
           - 如果content > 500字符: 取首250 + [...] + 尾250
        2. SentenceTransformer.encode(): 
           - 使用BGE-large-en-v1.5 (或指定的embedding_model)
           - 输出1024维向量 (MiniLM: 384维)
        3. 归一化embedding向量
        4. 计算余弦相似度
        5. 返回 top_k nodes
        """,
        inputs=["Query text", "Corpus", "embedding_model"],
        outputs=["Embedding results (List[Node])"],
        key_files=["benchmarks/baseline_system.py"],
    ),
    
    DataFlowNode(
        name="HybridRetrieverForBaseline",
        description="""
        融合检索 (benchmarks/baseline_system.py L252-275)
        数据流：
        1. 并行调用 BM25Retriever.retrieve() 和 SentenceEmbeddingRetriever.retrieve()
        2. RRF Fusion (Reciprocal Rank Fusion):
           - 对于BM25结果: score_i = 1 / (rrf_k + rank_i)
           - 对于embedding结果: score_j = 1 / (rrf_k + rank_j)
           - 合并分数: document_scores = sum per document
        3. 按融合分数排序
        4. 返回top_k融合结果
        
        RRF参数 (rrf_k=60):
        - 决定词序偏差和语义平衡
        - 值越大: BM25权重越大
        - 值越小: embedding权重越大
        """,
        inputs=["Query", "BM25 results", "Embedding results"],
        outputs=["Hybrid results (fused)"],
        key_files=["benchmarks/baseline_system.py"],
    ),
    
    DataFlowNode(
        name="L1VectorStrategy",
        description="""
        L1策略: 直接向量搜索 (arks/executor/l1_strategy.py)
        数据流：
        1. HybridRetriever.retrieve(query, top_k=5)
        2. 提取nodes的content/summary
        3. 构建上下文 (context) 
        4. 调用LLM: "Given context, answer query"
        5. 返回 ExecutionResult(answer, latency, cost)
        发出事件: GenerationEvent (tokens/cost)
        """,
        inputs=["Query", "Top-k nodes"],
        outputs=["ExecutionResult", "GenerationEvent"],
        key_files=["arks/executor/l1_strategy.py"],
    ),
    
    DataFlowNode(
        name="L2TreeWalkStrategy",
        description="""
        L2策略: 单路径树导航 (arks/executor/l2_strategy.py)
        数据流：
        1. 从root nodes开始
        2. 循环:
           a. 获取当前节点的children
           b. 构建children摘要列表
           c. LLM判断: "哪个child最相关?"
           d. 选择最相关的child继续
           e. 重复直到reach content node或max_depth
        3. 提取最终node的内容
        4. LLM生成答案
        5. 返回 ExecutionResult
        发出事件: GenerationEvent (multiple LLM calls)
        """,
        inputs=["Query", "Index tree"],
        outputs=["ExecutionResult", "GenerationEvent[]"],
        key_files=["arks/executor/l2_strategy.py"],
    ),
    
    DataFlowNode(
        name="L3MultiPathStrategy",
        description="""
        L3策略: 多路径beam搜索 (arks/executor/l3_strategy.py)
        数据流：
        1. 初始化beam宽度 (beam_width=3)
        2. 首轮搜索: 生成beam_width个初始候选
        3. 循环max_depth轮:
           - 对每个候选:
             a. 递归扩展到children
             b. LLM评分候选的相关度
           - 筛选top beam_width个候选继续
        4. 对最终beam_width个候选分别调用LLM生成答案
        5. 返回质量最高的答案
        发出事件: GenerationEvent[] (大量LLM调用)
        """,
        inputs=["Query", "Index tree", "beam_width"],
        outputs=["ExecutionResult", "GenerationEvent[]"],
        key_files=["arks/executor/l3_strategy.py"],
    ),
    
    DataFlowNode(
        name="ParallelSearchEngine",
        description="""
        并行搜索编排 (arks/search/parallel_engine.py)
        数据流：
        1. 为每个SearchPath创建asyncio任务
        2. 并发执行所有策略:
           - 同时跑L1 + L2 + L3
           - 每个策略独立消耗预算
           - BudgetContext共享同步成本消耗
        3. 任何一个路径达到quality_threshold就可以提前停止
        4. 收集所有SearchResult
        5. 发出 SearchPathEvent (路径执行详情)
        """,
        inputs=["Query", "Strategies to run", "Budget"],
        outputs=["SearchResult[]", "SearchPathEvent[]"],
        key_files=["arks/search/parallel_engine.py"],
    ),
    
    DataFlowNode(
        name="QualityEvaluator",
        description="""
        答案质量评估 (arks/evaluator/quality_evaluator.py)
        数据流：
        1. 对每个候选答案:
           a. LLM评估: faithfulness (忠实度)
           b. LLM评估: completeness (完整性)
           c. 计算composite_score = w1*faith + w2*complete
        2. 返回质量评分
        发出事件: (通常由AnswerSelector发出)
        """,
        inputs=["Query", "SearchResult[]"],
        outputs=["Quality scores", "GenerationEvent"],
        key_files=["arks/evaluator/quality_evaluator.py"],
    ),
    
    DataFlowNode(
        name="AnswerSelector",
        description="""
        答案选择与排序 (arks/search/answer_selector.py)
        数据流：
        1. 接收来自所有L1/L2/L3的SearchResult[]
        2. 调用QualityEvaluator评估每个候选
        3. 按composite_score排序
        4. 返回top-1答案和CompetitionResult
        5. 发出 QueryCompletedEvent (最终指标)
        """,
        inputs=["SearchResult[]"],
        outputs=["Final answer", "QueryCompletedEvent"],
        key_files=["arks/search/answer_selector.py"],
    ),
    
    DataFlowNode(
        name="MetricsCollector",
        description="""
        指标收集 (arks/observability/collector.py)
        数据流：
        1. 接收所有events:
           - RetrievalEvent (BM25, embedding统计)
           - GenerationEvent (token, cost)
           - SearchPathEvent (路径详情)
           - QueryCompletedEvent (最终结果)
        2. 按sink分发:
           - InMemoryMetricsSink: 保留在内存中
           - JSONLMetricsSink: 写入JSONL文件
        3. 聚合LLM成本: estimate_token_cost()
        """,
        inputs=["Event stream"],
        outputs=["Metrics JSONL", "In-memory event log"],
        key_files=["arks/observability/collector.py", "arks/observability/sinks.py"],
    ),
]

# ============================================================================
# 打印可视化
# ============================================================================

def print_data_flow():
    print("=" * 100)
    print("ARKS 数据流全景")
    print("=" * 100)
    
    for i, node in enumerate(DATA_FLOW, 1):
        print(f"\n{i}. {node.name}")
        print("-" * 100)
        print(node.description)
        print(f"\n   📥 Input:  {', '.join(node.inputs)}")
        print(f"   📤 Output: {', '.join(node.outputs)}")
        print(f"   📁 Code:   {', '.join(node.key_files)}")
    
    print("\n" + "=" * 100)
    print("数据流关键特征")
    print("=" * 100)
    print("""
    1. 并行执行 (async)
       L1, L2, L3 同时运行，不是串行
       → 充分利用并发，加快响应

    2. 成本感知
       每个策略都在BudgetContext中竞争预算
       → 高成本策略(L3)受限
       → 低成本策略(L1)优先

    3. 提前停止
       一旦某个路径达到quality_threshold可以停止其他路径
       → 平衡质量和成本

    4. 可观测性贯穿全程
       每个关键步骤都发出event到MetricsCollector
       → 完整的执行追踪
       → 性能和成本分析

    5. 文本优化融入检索
       BM25的分词（title权重）✅
       Embedding的截断（content智能保留）✅
       → 直接影响召回率和排序质量
    """)

def print_metric_collection_flow():
    print("\n" + "=" * 100)
    print("Metrics 数据流")
    print("=" * 100)
    print("""
    Event Generation (在各个执行点)
    │
    ├─ RetrievalEvent      (BM25Retriever.retrieve(), SentenceEmbeddingRetriever.retrieve())
    │  ├─ query
    │  ├─ bm25_results (count)
    │  ├─ embedding_results (count)
    │  ├─ latency_ms
    │  └─ timestamp
    │
    ├─ GenerationEvent     (LLM调用点: StrategyPlanner, QueryRewriter, L1/L2/L3, QualityEvaluator)
    │  ├─ query
    │  ├─ prompt_tokens
    │  ├─ completion_tokens
    │  ├─ total_tokens
    │  ├─ estimated_cost
    │  ├─ model_name
    │  └─ timestamp
    │
    ├─ SearchPathEvent     (每个策略完成)
    │  ├─ level (L1/L2/L3)
    │  ├─ query
    │  ├─ answer
    │  ├─ quality_score
    │  ├─ latency_ms
    │  ├─ cost
    │  └─ issues []
    │
    ├─ RoundCompletedEvent (每轮尝试完成)
    │  ├─ attempt
    │  ├─ strategies []
    │  ├─ results_count
    │  ├─ selected_score
    │  ├─ round_cost
    │  └─ decision
    │
    └─ QueryCompletedEvent (最终答案)
       ├─ trace_id
       ├─ final_answer
       ├─ quality_score
       ├─ total_cost
       ├─ total_latency_ms
       ├─ path_used
       └─ metadata
    
    ↓
    
    MetricsCollector.emit()
    ├─ InMemoryMetricsSink: events[]  (内存查询和操作)
    └─ JSONLMetricsSink: metrics.jsonl (持久化分析)
    """)

if __name__ == "__main__":
    print_data_flow()
    print_metric_collection_flow()
    
    print("\n" + "=" * 100)
    print("如何使用这些信息进行优化")
    print("=" * 100)
    print("""
    1. 性能瓶颈分析
       - 查看RetrievalEvent的latency: BM25与Embedding哪个慢?
       - 调整hybrid_alpha或rrf_k参数
    
    2. 成本优化
       - 查看GenerationEvent的token使用: 哪个LLM调用最贵?
       - 调整max_budget或阈值
    
    3. 召回率提升
       - 对比SearchPathEvent: L1 vs L2 vs L3的quality_score
       - 评估是否需要激活L3 (成本高 but 质量更好)
    
    4. 文本处理效果
       - 测试不同的embedding_model (MiniLM vs BGE-large)
       - 观察recall@1, recall@10指标
       - 应用我们的优化: title权重降低 + content智能截断
    """)
