#!/usr/bin/env python3
"""
日志和Metrics启用配置 — 可直接复制到 run_public_baseline.py 中使用
"""

from datetime import datetime
from pathlib import Path
from typing import Optional

# ============================================================================
# 第一步：启用Structured Logging
# ============================================================================

def enable_structured_logging(level: str = "INFO") -> None:
    """
    启用ARKS结构化日志系统。
    
    Usage:
        enable_structured_logging(level="DEBUG")
    
    这会：
    - 设置root logger级别
    - 启用所有StructuredLogger的输出到stderr
    """
    from arks.utils.tracing import configure_logging
    
    configure_logging(level=level)
    print(f"✅ Structured logging enabled at level: {level}")


# ============================================================================
# 第二步：启用Metrics收集和持久化
# ============================================================================

def setup_metrics_collection(output_dir: Optional[Path] = None) -> "MetricsCollector":
    """
    设置metrics收集到JSONL文件。
    
    Usage:
        collector = setup_metrics_collection(output_dir=Path("logs"))
    
    这会：
    - 创建带时间戳的日志目录
    - 初始化JSONLMetricsSink写入metrics.jsonl
    - 并行初始化InMemoryMetricsSink用于运行时查询
    
    Returns:
        MetricsCollector 实例，可注入到搜索引擎
    """
    from arks.observability import (
        MetricsCollector,
        JSONLMetricsSink,
        InMemoryMetricsSink,
    )
    
    # 创建日志目录
    if output_dir is None:
        output_dir = Path("logs")
    
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # 时间戳子目录
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_dir = output_dir / f"session_{timestamp}"
    session_dir.mkdir(parents=True, exist_ok=True)
    
    # 创建sinks
    metrics_file = session_dir / "metrics.jsonl"
    json_sink = JSONLMetricsSink(str(metrics_file))
    memory_sink = InMemoryMetricsSink()
    
    # 创建collector
    collector = MetricsCollector(sinks=[json_sink, memory_sink])
    
    print(f"✅ Metrics collection enabled")
    print(f"   Metrics file: {metrics_file}")
    print(f"   Session dir: {session_dir}")
    
    return collector


# ============================================================================
# 第三步：集成到 run_public_baseline.py
# ============================================================================

INTEGRATION_CODE = '''
# 在 async_main() 函数开始处添加以下代码：

from docs_ARCHITECTURE_AND_LOGGING import enable_structured_logging, setup_metrics_collection

async def async_main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    
    # ✅ 新增：启用日志和metrics
    enable_structured_logging(level="INFO")  # 或 "DEBUG" 以获得更详细的输出
    collector = setup_metrics_collection(output_dir=args.output)
    
    # 现有代码继续...
    if args.seed is not None:
        random.seed(args.seed)
    
    runner = BenchmarkRunner()
    strategy = args.strategy
    system = BaselineSystemAdapter(
        reuse_index=not args.force,
        rebuild_index=args.force,
        strategy=strategy,
        embedding_model=args.embedding_model,
    )
    
    # ... rest of code
'''


# ============================================================================
# 第四步：日志查看工具
# ============================================================================

def analyze_metrics(metrics_file: Path) -> dict:
    """
    分析生成的metrics JSONL文件。
    
    Usage:
        metrics = analyze_metrics(Path("logs/session_xxx/metrics.jsonl"))
        print(metrics)
    """
    import json
    
    if not metrics_file.exists():
        print(f"❌ Metrics file not found: {metrics_file}")
        return {}
    
    events = []
    with open(metrics_file, 'r') as f:
        for line in f:
            if line.strip():
                events.append(json.loads(line))
    
    # 统计各类事件
    event_types = {}
    for event in events:
        event_type = event.get('event_type', 'unknown')
        event_types[event_type] = event_types.get(event_type, 0) + 1
    
    # 统计检索指标
    retrieval_events = [e for e in events if e.get('event_type') == 'retrieval']
    total_bm25 = sum(e.get('bm25_results', 0) for e in retrieval_events)
    total_embedding = sum(e.get('embedding_results', 0) for e in retrieval_events)
    avg_bm25 = total_bm25 / len(retrieval_events) if retrieval_events else 0
    avg_embedding = total_embedding / len(retrieval_events) if retrieval_events else 0
    
    # 统计成本
    generation_events = [e for e in events if e.get('event_type') == 'generation']
    total_cost = sum(e.get('estimated_cost', 0) for e in generation_events)
    total_tokens = sum(e.get('total_tokens', 0) for e in generation_events)
    
    results = {
        'total_events': len(events),
        'event_types': event_types,
        'retrieval_stats': {
            'total_bm25_results': total_bm25,
            'total_embedding_results': total_embedding,
            'avg_bm25_per_query': round(avg_bm25, 2),
            'avg_embedding_per_query': round(avg_embedding, 2),
            'num_retrieval_events': len(retrieval_events),
        },
        'cost_stats': {
            'total_tokens': total_tokens,
            'total_cost_usd': round(total_cost, 4),
            'avg_cost_per_generation': round(total_cost / len(generation_events), 6) if generation_events else 0,
            'num_generation_events': len(generation_events),
        },
    }
    
    return results


# ============================================================================
# 第五步：日志配置文件样本（可选）
# ============================================================================

LOGGING_CONFIG_SAMPLE = """
# 可选：如果要更细粒度控制日志格式，创建 logging.conf 文件

[loggers]
keys=root,arks.search,arks.retrieval,arks.executor,arks.observability

[handlers]
keys=console,file

[formatters]
keys=standard

[logger_root]
level=INFO
handlers=console,file

[logger_arks.search]
level=DEBUG
handlers=console
qualname=arks.search

[logger_arks.retrieval]
level=DEBUG
handlers=console
qualname=arks.retrieval

[logger_arks.executor]
level=DEBUG
handlers=console
qualname=arks.executor

[logger_arks.observability]
level=INFO
handlers=console
qualname=arks.observability

[handler_console]
class=StreamHandler
level=DEBUG
formatter=standard
args=(sys.stderr,)

[handler_file]
class=FileHandler
level=DEBUG
formatter=standard
args=('arks.log',)

[formatter_standard]
format=%(asctime)s [%(name)s] %(levelname)s: %(message)s
"""


if __name__ == "__main__":
    print("=" * 80)
    print("ARKS 日志和Metrics配置指南")
    print("=" * 80)
    
    print("\n✅ 要启用日志，在 run_public_baseline.py 中：\n")
    print(INTEGRATION_CODE)
    
    print("\n✅ 然后运行基准测试：")
    print("""
    python benchmarks/run_public_baseline.py --dataset scifact --full --force \\
      --embedding-model BAAI/bge-large-en-v1.5
    """)
    
    print("\n✅ CMDing前后的日志输出会在：")
    print("    1. Console: 实时日志输出")
    print("    2. logs/session_*/metrics.jsonl: 详细的结构化metrics")
    
    print("\n✅ 分析metrics示例：")
    print("""
    from docs_ARCHITECTURE_AND_LOGGING import analyze_metrics
    from pathlib import Path
    
    metrics = analyze_metrics(Path("logs/session_20260329_120000/metrics.jsonl"))
    print(f"Total events: {metrics['total_events']}")
    print(f"BM25 results: {metrics['retrieval_stats']['total_bm25_results']}")
    print(f"Total cost: ${metrics['cost_stats']['total_cost_usd']}")
    """)
    
    print("\n" + "=" * 80)
