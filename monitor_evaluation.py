#!/usr/bin/env python3
"""
实时监控BGE-large评估进程
"""

import json
import time
from pathlib import Path
from datetime import datetime

def monitor_metrics():
    """实时监控metrics JSONL文件"""
    
    # 找最新的metrics文件
    logs_dir = Path("benchmarks/results")
    log_dirs = sorted(logs_dir.glob("logs_*"), reverse=True)
    
    if not log_dirs:
        print("❌ 未找到logs目录，评估可能未启动")
        return
    
    metrics_file = log_dirs[0] / "metrics.jsonl"
    
    print("=" * 100)
    print(f"📊 实时监控 - BGE-large SciFact评估")
    print("=" * 100)
    print(f"📁 监控目录: {log_dirs[0]}")
    print(f"📊 Metrics文件: {metrics_file}")
    print()
    
    last_line_count = 0
    event_counts = {}
    
    while True:
        if not metrics_file.exists():
            print(f"⏳ 等待metrics文件... ({metrics_file})")
            time.sleep(2)
            continue
        
        try:
            with open(metrics_file, 'r') as f:
                lines = f.readlines()
            
            current_line_count = len(lines)
            
            if current_line_count > last_line_count:
                # 有新的events
                new_events = lines[last_line_count:]
                
                for line in new_events:
                    if line.strip():
                        try:
                            event = json.loads(line)
                            event_type = event.get('event_type', 'unknown')
                            event_counts[event_type] = event_counts.get(event_type, 0) + 1
                        except json.JSONDecodeError:
                            pass
                
                last_line_count = current_line_count
            
            # 显示统计
            print(f"\r⏱️  {datetime.now().strftime('%H:%M:%S')} | ", end="")
            print(f"总events: {current_line_count} | ", end="")
            
            for event_type, count in sorted(event_counts.items()):
                print(f"{event_type}: {count} | ", end="")
            
            print(" " * 50, end="")
            
            # 每10秒检查一次，不用sleep阻塞
            time.sleep(2)
            
        except Exception as e:
            print(f"⚠️ 错误: {e}")
            time.sleep(5)

if __name__ == "__main__":
    try:
        monitor_metrics()
    except KeyboardInterrupt:
        print("\n\n✋ 监控停止")
