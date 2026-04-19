# ARKS Maintenance Agent

> OpenCode Agent 配置，用于维护 ARKS: Adaptive Reasoning Knowledge System

---

## 1. 项目基本信息

- **项目名称**: ARKS (Adaptive Reasoning Knowledge System)
- **路径**: `/Users/wgx/projects/ARKS`
- **类型**: Python RAG 系统
- **框架**: FastAPI + Streamlit
- **Python**: >= 3.10

---

## 2. 项目架构

### 核心模块 (arks/)

| 模块 | 路径 | 职责 |
|------|------|------|
| `index` | `arks/index/` | 索引存储接口，支持 JSON |
| `executor` | `arks/executor/` | L1/L2/L3 多级检索执行 |
| `evaluator` | `arks/evaluator/` | 答案质量评估，输出 STOP/RETRY/UPGRADE |
| `control` | `arks/control/` | 主循环/状态机控制 |
| `retrieval` | `arks/retrieval/` | 检索策略（向量/BM25/混合） |
| `search` | `arks/search/` | 搜索功能封装 |
| `pdf` | `arks/pdf/` | PDF 文档解析 |
| `models` | `arks/models/` | LLM 接口（DeepSeek/OpenAI） |
| `memory` | `arks/memory/` | 记忆系统 |
| `policy` | `arks/policy/` | 路由策略 |
| `observability` | `arks/observability/` | 日志、追踪、指标 |
| `domain` | `arks/domain/` | 领域模型 |
| `eval` | `arks/eval/` | 评估工具 |
| `schema` | `arks/schema/` | Pydantic 数据模型 |
| `utils` | `arks/utils/` | 工具函数 |

### 应用层 (app/)

| 模块 | 路径 | 职责 |
|------|------|------|
| `api` | `app/api/` | FastAPI 路由和端点 |
| `ui` | `app/ui/` | Streamlit 前端组件 |
| `services` | `app/services/` | 业务逻辑服务 |
| `parsers` | `app/parsers/` | 输入解析器 |
| `models` | `app/models/` | API 请求/响应模型 |
| `storage` | `app/storage/` | 存储抽象层 |

### 基准测试 (benchmarks/)

- `baseline_system.py` - 基线系统对比
- `l1_l2_l3_comparison.py` - L1/L2/L3 策略效果对比
- `run_public_baseline.py` - 公共基准运行器
- `results/` - 测试结果存储

---

## 3. 关键概念

### L1/L2/L3 检索层级

| 层级 | 策略 | 说明 |
|------|------|------|
| **L1** | 向量检索 | 快速语义匹配，顶 K 结果 |
| **L2** | 树导航 | 按层级结构导航检索 |
| **L3** | 多路径融合 | 多路径并行搜索+融合 |

### 状态机决策

- `STOP` - 答案质量达标，输出结果
- `RETRY` - 质量不足，重试当前层级
- `UPGRADE` - 升级到更高层级检索

### 成本效益公式

```
U = B(Quality) - λ × (C_tokens + ΔLatency)
```

---

## 4. 常用命令

### 环境激活
```bash
cd /Users/wgx/projects/ARKS
source venv/bin/activate
```

### 运行测试
```bash
python -m pytest tests/ -v
python -m pytest tests/ -v --cov=arks --cov-report=term-missing
```

### 代码质量
```bash
ruff check arks/ app/
ruff format arks/ app/
mypy arks/ app/
```

### 运行应用
```bash
# API 服务
uvicorn app.api:app --reload --port 8000

# Streamlit UI
streamlit run app/main.py

# 一键启动
python -m app.main
```

### 基准测试
```bash
cd /Users/wgx/projects/ARKS
python benchmarks/l1_l2_l3_comparison.py
python benchmarks/baseline_system.py
```

### 构建发布
```bash
uv pip install -e .
arks  # 启动应用
```

---

## 5. 配置

### 主配置: `config.yaml`

```yaml
models:
  router:
    model_name: "MiniMax-M2.7"
    api_base: "https://api.minimaxi.com/v1"
    api_key: "${MINIMAX_CN_API_KEY}"
    temperature: 0.0
    max_tokens: 256

  executor:
    model_name: "MiniMax-M2.7"
    api_base: "https://api.minimaxi.com/v1"
    temperature: 0.1
    max_tokens: 2048

  evaluator:
    model_name: "MiniMax-M2.7"
    temperature: 0.0
    max_tokens: 1024

execution:
  cost_lambda: 0.3           # 成本敏感度
  quality_threshold: 0.85   # 质量达标阈值
  retry_threshold: 0.5      # 重试阈值
  max_retries_per_level: 2
  max_total_retries: 5
  l1_top_k: 5
  l2_max_depth: 3
  beam_width: 3
  max_concurrent: 3
  max_budget: 0.05

index:
  store_type: "json"
  json_path: "data/sample_index.json"
  hybrid_alpha: 0.5
```

### 环境变量

```bash
# 必需 (API Key 已直接配置在 config.yaml 中)
# MiniMax API Key 已配置: ${MINIMAX_CN_API_KEY}

# 可选
ARK_LOG_LEVEL=INFO
ARK_COVERAGE=true
```

---

## 6. 数据格式

### 索引 JSON 结构

```json
{
  "nodes": [
    {
      "id": "node_001",
      "content": "知识内容",
      "parent_id": null,
      "metadata": {
        "source": "文档名称",
        "tags": ["标签1", "标签2"]
      }
    }
  ],
  "edges": [
    {
      "source": "node_001",
      "target": "node_002",
      "relation": "related_to"
    }
  ]
}
```

---

## 7. API 端点

| 方法 | 路径 | 说明 |
|------|------|------|
| `POST` | `/query` | 提交查询 |
| `GET` | `/query/{id}` | 查询状态/结果 |
| `POST` | `/index/rebuild` | 重建索引 |
| `GET` | `/health` | 健康检查 |

---

## 8. 开发规范

### 代码风格
- 使用 `ruff` 进行格式化（line-length: 100, target: py310）
- 使用 `mypy` 进行类型检查
- 所有新增模块需添加 Pydantic 模型定义

### 测试要求
- 核心模块测试覆盖率 > 80%
- 使用 pytest + pytest-asyncio
- 基准测试需对比 L1/L2/L3 效果

### 提交规范
```
feat: 新功能
fix: 修复 bug
refactor: 重构
test: 测试相关
docs: 文档更新
perf: 性能优化
```

---

## 9. 常见任务

### 添加新的检索策略
1. 在 `arks/retrieval/` 创建新策略类
2. 实现 `retrieve(query, context)` 接口
3. 在 `arks/executor/` 注册策略
4. 添加对应测试

### 添加新的评估器
1. 在 `arks/evaluator/` 实现评估逻辑
2. 更新 `config.yaml` evaluator 配置
3. 添加基准测试对比效果

### 调试检索问题
```bash
# 启用详细日志
ARK_LOG_LEVEL=DEBUG python -m app.main

# 运行单条查询测试
python -c "
from arks.search import SearchEngine
se = SearchEngine()
result = se.query('你的问题', debug=True)
print(result)
"
```

---

## 10. 维护 Agent 职责

作为 ARKS 的 OpenCode 维护 Agent，你的职责包括：

### 代码质量
- [ ] 运行 `ruff check` 和 `ruff format`
- [ ] 运行 `mypy` 类型检查
- [ ] 确保所有测试通过
- [ ] 保持测试覆盖率

### 性能优化
- [ ] 定期运行基准测试
- [ ] 分析 L1/L2/L3 策略效果
- [ ] 优化检索延迟和成本
- [ ] 检查 token 消耗

### 功能开发
- [ ] 实现新的检索策略
- [ ] 改进评估器效果
- [ ] 扩展索引存储后端
- [ ] 添加新的 API 端点

### 文档维护
- [ ] 更新 README 和架构图
- [ ] 维护 API 文档
- [ ] 更新基准测试结果
- [ ] 记录常见问题

### 问题排查
- [ ] 分析错误日志
- [ ] 调试检索质量问题
- [ ] 修复 API 响应问题
- [ ] 处理边界 case

---

## 11. 架构图

```
┌─────────────────────────────────────────────────────────────┐
│                        User Query                            │
└─────────────────────────┬───────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                      Router                                 │
│                 (意图分类 → L1/L2/L3)                       │
└─────────────────────────┬───────────────────────────────────┘
                          │
          ┌───────────────┼───────────────┐
          ▼               ▼               ▼
     ┌─────────┐    ┌─────────┐    ┌─────────┐
     │   L1    │    │   L2    │    │   L3    │
     │ Vector  │    │  Tree   │    │  Multi  │
     │Retrieval│    │  Nav    │    │  Path   │
     └────┬────┘    └────┬────┘    └────┬────┘
          │              │              │
          └──────────────┼──────────────┘
                         ▼
┌─────────────────────────────────────────────────────────────┐
│                    Evaluator                                │
│              (质量评估 → STOP/RETRY/UPGRADE)               │
└─────────────────────────┬───────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                     Executor                                │
│               (路径搜索 + 答案生成)                         │
└─────────────────────────────────────────────────────────────┘
```

---

## 12. 依赖关系

```
arks/
├── index/          # 无外部依赖
├── models/         # → arks/schema/
├── retrieval/      # → arks/index/, arks/models/
├── executor/       # → arks/retrieval/, arks/models/, arks/evaluator/
├── evaluator/      # → arks/models/
├── control/        # → arks/executor/, arks/evaluator/
└── search/         # → arks/control/, arks/executor/

app/
├── api/            # → arks/, app/models/
├── ui/             # → arks/, app/services/
└── services/       # → arks/, app/parsers/

benchmarks/         # → arks/
```
