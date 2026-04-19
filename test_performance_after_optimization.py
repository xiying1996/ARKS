#!/usr/bin/env python3
"""
性能优化验证脚本

运行方式：
    python test_performance_after_optimization.py
"""

import json
import requests
import time
from datetime import datetime


def test_query(query: str) -> dict:
    """测试单个查询的性能"""
    url = "http://localhost:8000/api/chat/query"
    
    print(f"\n{'='*60}")
    print(f"📝 查询: {query}")
    print(f"⏰ 时间: {datetime.now().strftime('%H:%M:%S')}")
    print(f"{'='*60}")
    
    start_time = time.time()
    
    try:
        response = requests.post(
            url,
            json={"query": query},
            timeout=120  # 设置 120 秒超时
        )
        response.raise_for_status()
        data = response.json()
        
        elapsed = time.time() - start_time
        
        print(f"\n✅ 响应成功")
        print(f"⏱️  总耗时: {elapsed:.1f}s")
        
        # 尝试从响应中提取指标
        if "metrics" in data:
            metrics = data["metrics"]
            print(f"\n📊 质量评分: {metrics.get('quality_score', 'N/A'):.1%}")
            print(f"💾 缓存命中: {metrics.get('cache_hit', False)}")
            print(f"💰 成本: ${metrics.get('estimated_cost', 0):.4f}")
            if "total_latency_ms" in metrics:
                print(f"⏱️  详细耗时: {metrics['total_latency_ms']:.0f}ms")
        
        # 显示答案摘要
        if "answer" in data:
            answer = data["answer"]
            preview = answer[:80] + "..." if len(answer) > 80 else answer
            print(f"\n📖 答案摘要: {preview}")
        
        return {
            "query": query,
            "elapsed_seconds": elapsed,
            "success": True,
            "data": data
        }
        
    except requests.exceptions.Timeout:
        elapsed = time.time() - start_time
        print(f"❌ 超时（{elapsed:.0f}s后）")
        return {
            "query": query,
            "elapsed_seconds": elapsed,
            "success": False,
            "error": "timeout"
        }
    except Exception as e:
        elapsed = time.time() - start_time
        print(f"❌ 错误: {str(e)}")
        return {
            "query": query,
            "elapsed_seconds": elapsed,
            "success": False,
            "error": str(e)
        }


def main():
    """运行性能测试"""
    
    print("\n" + "="*60)
    print("🚀 ARKS 性能优化验证")
    print("="*60)
    print("\n⚙️  优化内容：")
    print("  • max_depth: 10 → 3")
    print("  • max_budget: $0.02 → $0.05")
    print("  • query expansion: 改进")
    print("  • cache_size: 256")
    
    # 测试查询列表
    test_queries = [
        "这本书第7章讲了什么内容？",
        "这本书第8章讲了什么内容？",
        "行为经济学的起源是什么？",
    ]
    
    results = []
    
    for query in test_queries:
        result = test_query(query)
        results.append(result)
        time.sleep(1)  # 查询之间间隔 1 秒
    
    # 总结
    print("\n" + "="*60)
    print("📈 性能总结")
    print("="*60)
    
    successful = [r for r in results if r["success"]]
    failed = [r for r in results if not r["success"]]
    
    if successful:
        times = [r["elapsed_seconds"] for r in successful]
        avg_time = sum(times) / len(times)
        min_time = min(times)
        max_time = max(times)
        
        print(f"\n✅ 成功查询: {len(successful)}/{len(results)}")
        print(f"   • 平均耗时: {avg_time:.1f}s")
        print(f"   • 最快: {min_time:.1f}s")
        print(f"   • 最慢: {max_time:.1f}s")
        
        print(f"\n🎯 预期目标:")
        print(f"   • 优化前: 33-48s")
        print(f"   • 优化后: <5s")
        
        if avg_time < 10:
            print(f"   ✅ 性能改善成功！平均耗时降低至 {avg_time:.1f}s")
        else:
            print(f"   ⚠️  耗时仍偏高，可能需要进一步优化")
    
    if failed:
        print(f"\n❌ 失败查询: {len(failed)}/{len(results)}")
        for r in failed:
            print(f"   • {r['query']}: {r['error']}")
    
    print("\n" + "="*60)
    print("💡 下一步建议：")
    print("   1. 查看 logs/api_session_*/metrics.jsonl 中的详细指标")
    print("   2. 对比 'latency_ms' 和 'estimated_cost' 字段")
    print("   3. 监控 'valid_results' 和 'cache_hit' 的变化")
    print("="*60 + "\n")


if __name__ == "__main__":
    main()
