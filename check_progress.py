#!/usr/bin/env python3
"""
🔍 评估进度检查脚本
"""
import json
from pathlib import Path
from collections import Counter
import sys

def check_evaluation_progress():
    """检查评估进度"""
    
    # 找到最新的metrics文件
    results_dir = Path("benchmarks/results")
    log_dirs = sorted(results_dir.glob("logs_*/"), 
                     key=lambda p: p.name, reverse=True)
    
    if not log_dirs:
        print("❌ 未找到logs目录")
        return
    
    latest_log_dir = log_dirs[0]
    metrics_file = latest_log_dir / "metrics.jsonl"
    
    if not metrics_file.exists():
        print(f"⏳ Metrics文件尚未创建: {metrics_file}")
        return
    
    # 读取所有events
    events = []
    try:
        with open(metrics_file) as f:
            for line in f:
                try:
                    events.append(json.loads(line))
                except:
                    pass
    except:
        print(f"⚠️  无法读取metrics文件")
        return
    
    if not events:
        print("⏳ 等待events记录...")
        return
    
    # 统计分析
    event_types = Counter(e.get('event_type', 'unknown') for e in events)
    
    print("\n" + "="*70)
    print(f"📊 评估进度（来自: {metrics_file.parent.name}）")
    print("="*70)
    
    print(f"\n📈 Event统计 (总计: {len(events)})")
    for event_type, count in event_types.most_common():
        print(f"  • {event_type}: {count}")
    
    # 分析generation events
    gen_events = [e for e in events if e.get('event_type') == 'generation']
    if gen_events:
        total_tokens = sum(e.get('total_tokens', 0) for e in gen_events)
        total_cost = sum(e.get('estimated_cost', 0) for e in gen_events)
        print(f"\n💰 生成调用统计")
        print(f"  • 总调用次数: {len(gen_events)}")
        print(f"  • 总tokens: {total_tokens:,}")
        print(f"  • 预计成本: ${total_cost:.4f}")
        
        # 计算平均值
        avg_tokens = total_tokens / len(gen_events) if gen_events else 0
        print(f"  • 平均tokens/调用: {avg_tokens:.1f}")
    
    # 分析retrieval events
    ret_events = [e for e in events if e.get('event_type') == 'retrieval']
    if ret_events:
        print(f"\n🔍 检索统计")
        print(f"  • 检索次数: {len(ret_events)}")
        
        avg_latency = sum(e.get('latency_ms', 0) for e in ret_events) / len(ret_events) if ret_events else 0
        print(f"  • 平均延迟: {avg_latency:.1f}ms")
    
    # 分析query completed events
    query_events = [e for e in events if e.get('event_type') == 'query_completed']
    if query_events:
        print(f"\n✅ 完成查询统计")
        print(f"  • 完成查询数: {len(query_events)}")
        
        # 分析质量指标
        answer_hit = sum(1 for e in query_events if e.get('answer_hit'))
        answer_hit_rate = answer_hit / len(query_events) if query_events else 0
        print(f"  • 答案命中率: {answer_hit_rate*100:.1f}%")
        
        # 统计scores
        if query_events and 'final_score_map' in query_events[0]:
            avg_score_map = sum(e.get('final_score_map', 0) for e in query_events) / len(query_events)
            print(f"  • 平均MAP: {avg_score_map:.4f}")
    
    print("\n" + "="*70)
    print(f"✨ 继续监控: tail -f {metrics_file}")
    print("="*70 + "\n")

if __name__ == "__main__":
    check_evaluation_progress()
