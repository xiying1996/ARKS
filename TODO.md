# ARKS 维护 TODO

> 最后更新: 2026-04-15

---

## P0 - 紧急/必须

### 代码质量
- [ ] **修复 ruff check 错误** - 检查 `ruff check arks/ app/` 输出
- [ ] **修复 mypy 类型错误** - 检查 `mypy arks/ app/` 输出
- [ ] **运行完整测试套件** - `python -m pytest tests/ -v`
- [ ] **验证 config.yaml API Key 安全** - 确认 gitignore 包含 config.yaml

### 核心功能
- [ ] **API 端点测试** - 验证 `/query`, `/health` 端点正常
- [ ] **索引加载验证** - 确认 `data/sample_index.json` 存在且格式正确
- [ ] **DeepSeek 连接测试** - 验证三个模型（router/executor/evaluator）均可调用

---

## P1 - 重要

### 性能优化
- [ ] **运行 L1/L2/L3 对比基准** - `python benchmarks/l1_l2_l3_comparison.py`
- [ ] **分析 token 消耗** - 检查 cost_lambda 和 max_budget 设置
- [ ] **优化向量检索速度** - 考虑添加向量缓存

### 功能增强
- [ ] **添加新数据源支持** - 支持加载外部 JSON/CSV 知识库
- [ ] **实现答案缓存** - 相同 query 直接返回缓存结果
- [ ] **添加批量查询接口** - `/query/batch` 端点

### 测试覆盖
- [ ] **executor 模块测试** - 覆盖率 > 80%
- [ ] **evaluator 模块测试** - 覆盖率 > 80%
- [ ] **API 集成测试** - 使用 FastAPI TestClient

---

## P2 - 改进

### 代码质量
- [ ] **添加类型注解** - 为无注解的公开接口添加类型
- [ ] **提取公共常量** - 将 magic number 提取为配置
- [ ] **统一错误处理** - 定义 ARKS 专属异常类

### 文档
- [ ] **更新架构图** - Mermaid 图表同步最新代码
- [ ] **API 文档** - 使用 OpenAPI/Swagger 自动生成
- [ ] **添加使用示例** - `examples/` 目录

### 可观测性
- [ ] **添加结构化日志** - 统一 JSON 日志格式
- [ ] **添加指标埋点** - 关键操作的耗时/计数
- [ ] **性能监控面板** - Streamlit 监控页面

---

## P3 - 探索

### 高级功能
- [ ] **多模型支持** - 支持 Claude/GPT-4 作为备选
- [ ] **向量数据库后端** - 支持 Qdrant/Milvus 替代 JSON
- [ ] **增量索引更新** - 支持动态添加新节点
- [ ] **用户反馈学习** - 根据用户纠正改进检索

### 工程化
- [ ] **Docker 部署** - 添加 Dockerfile
- [ ] **CI/CD 流水线** - GitHub Actions 自动测试
- [ ] **性能基准追踪** - 记录每次 PR 的基准变化

---

## 问题追踪

### 已知问题
| 问题 | 严重度 | 状态 | 备注 |
|------|--------|------|------|
| config.yaml 包含硬编码 API Key | 高 | 待修复 | 已加入 gitignore |
| 基准测试结果波动大 | 中 | 调查中 | 需增加 warmup |
| PDF 解析大文件超时 | 低 | 已知限制 | 需优化流式处理 |

### 性能基准

| 指标 | 当前值 | 目标值 | 状态 |
|------|--------|--------|------|
| L1 平均延迟 | ? | < 500ms | 待测 |
| L2 平均延迟 | ? | < 1s | 待测 |
| L3 平均延迟 | ? | < 2s | 待测 |
| Token 成本/千次查询 | ? | < $0.5 | 待测 |

---

## 快捷命令

```bash
# 快速检查
cd /Users/wgx/projects/ARKS && source venv/bin/activate

# 1. 代码质量检查
ruff check arks/ app/ && ruff format --check arks/ app/ && mypy arks/ app/

# 2. 运行测试
python -m pytest tests/ -v --cov=arks --cov-report=term-missing

# 3. 运行基准
python benchmarks/l1_l2_l3_comparison.py

# 4. 启动服务
uvicorn app.api:app --reload --port 8000
streamlit run app/main.py

# 5. 完整开发流程
ruff check arks/ app/ && ruff format arks/ app/ && mypy arks/ app/ && python -m pytest tests/ -v
```

---

## 🔄 双 Agent 自动闭环

### 架构

```
Hermes Cron (定时触发)
      │
      ├──▶ Reporter Agent (每 6 小时)
      │         │
      │         ▼
      │    运行检查 → 生成报告
      │    📁 .reports/REPORT_*.md
      │
      └──▶ Developer Agent (每 12 小时)
                │
                ▼
           读取报告 → 拆解任务 → 实施修复 → 验证测试
                │
                ▼
           📁 .reports/COMPLETION_*.md
```

### Agent 技能

| Agent | 技能文件 | 职责 |
|-------|---------|------|
| **Reporter** | `~/.hermes/skills/arks-reporter/SKILL.md` | 发现问题、生成需求报告 |
| **Developer** | `~/.hermes/skills/arks-developer/SKILL.md` | 读取报告、完成修复闭环 |

### 报告目录

```
/Users/wgx/projects/ARKS/.reports/
├── INDEX.md                    # 报告索引（最新+历史）
├── REPORT_20260415_090000.md   # Reporter 生成的检查报告
└── COMPLETION_20260415_210000.md # Developer 生成的完成报告
```

### 设置 Cron 任务

**方法 1: 通过 Hermes CLI**

```bash
# 创建 Reporter Cron (每 6 小时)
hermes cron create "every 6h" \
  --skill arks-reporter \
  --name "ARKS Reporter"

# 创建 Developer Cron (每 12 小时)
hermes cron create "every 12h" \
  --skill arks-developer \
  --name "ARKS Developer"
```

**方法 2: 通过对话设置**

```
"每 6 小时运行一次 arks-reporter skill 检查 ARKS 项目代码质量"
"每 12 小时运行一次 arks-developer skill 读取报告并修复问题"
```

**方法 3: 手动触发（测试用）**

```bash
# 手动运行 Reporter
hermes chat "运行 arks-reporter skill 检查 /Users/wgx/projects/ARKS"

# 手动运行 Developer
hermes chat "运行 arks-developer skill 处理 /Users/wgx/projects/ARKS"
```

### Cron 任务管理

```bash
# 查看所有 Cron 任务
hermes cron list

# 暂停 Reporter
hermes cron pause <job_id>

# 恢复 Cron
hermes cron resume <job_id>

# 删除 Cron
hermes cron remove <job_id>

# 手动触发一次
hermes cron trigger <job_id>
```

### 闭环流程详解

**Reporter Agent 工作流：**
1. 激活 venv 环境
2. 并行执行：`ruff check` + `mypy` + `pytest` + 基准测试
3. 收集错误、警告、性能数据
4. 生成结构化报告 `REPORT_YYYYMMDD_HHMMSS.md`
5. 更新 `INDEX.md` 索引

**Developer Agent 工作流：**
1. 检查 `INDEX.md` 是否有未处理报告
2. 按 P0 > P1 > P2 优先级处理
3. 每个问题：读取文件 → 修复 → 验证 → 测试
4. 生成完成报告 `COMPLETION_YYYYMMDD_HHMMSS.md`
5. 更新 `INDEX.md` 状态

### 状态流转

```
[Reporter 生成报告]
       │
       ▼
INDEX.md: 状态 = "待处理"
       │
       ▼
[Developer 处理中]
       │
       ├──▶ 全部完成 → INDEX.md: 状态 = "已完成"
       │
       └──▶ 部分完成 → INDEX.md: 状态 = "部分完成，待处理项: ..."
```

### 自定义调度频率

根据项目活跃度调整：

| 场景 | Reporter 频率 | Developer 频率 |
|------|--------------|---------------|
| 快速迭代期 | 每 2 小时 | 每 6 小时 |
| 正常开发 | 每 6 小时 | 每 12 小时 |
| 维护期 | 每天 1 次 | 每天 1 次 |

### 注意事项

1. **API 配额** - 每次 Reporter 运行约消耗 5000-10000 tokens
2. **Developer 权限** - 会修改代码，确保在 git 分支上工作
3. **报告积累** - 定期清理 `.reports/` 目录，保留最近 30 份
4. **紧急处理** - P0 问题会自动升级，可设置即时通知

### 扩展：即时通知

 Reporter 发现 P0 问题时，通过微信/Telegram 通知：

```
"🚨 ARKS P0 问题: ruff check 失败
文件: arks/evaluator/quality.py
问题: 未使用的导入 'sys'
详情: .reports/REPORT_20260415_090000.md"
```

（需要配置 Hermes 的通知平台）

