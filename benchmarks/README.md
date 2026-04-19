# Benchmarks

基准测试框架，用于在公开数据集上评估 ARKS 系统的检索和问答能力。

## 目录结构

```
benchmarks/
├── __init__.py                    # 空模块标记
├── baseline_system.py             # 基线系统适配器（BM25 / Semantic / Hybrid）
├── run_public_baseline.py         # CLI 入口：分层执行模式
├── download_public_baselines.py    # 数据集下载脚本
├── data/                          # 标准化后的可评测数据
├── cache/                         # 索引和 embedding 缓存
├── results/                       # JSON 输出结果
└── .hf_probe/                     # HuggingFace 下载缓存
```

## 核心架构

### 1. 类型系统 (`arks/benchmark/types.py`)

| 类型 | 职责 |
|------|------|
| `CorpusDocument` | 规范化语料库文档 (doc_id, title, text, metadata) |
| `EvalExample` | 单个评测样本 (example_id, query, gold_node_ids, gold_answer_contains) |
| `BenchmarkDataset` | 规范化后的完整数据集 (name, language, task, examples, corpus) |
| `DatasetManifest` | 数据集加载配置 (adapter, files, config) |
| `SuiteManifest` | 数据集套件配置 |

### 2. 数据集适配器 (`arks/benchmark/adapters.py`)

将不同格式的公开数据集统一转换为 `BenchmarkDataset`：

| 适配器 | 支持格式 | 任务类型 |
|--------|---------|---------|
| `BEIRDatasetAdapter` | BEIR JSONL + TSV qrels | retrieval |
| `MIRACLDatasetAdapter` | MIRACL JSONL + TSV | retrieval |
| `JSONQADatasetAdapter` | 自定义 JSON/JSONL | hybrid / retrieval / answer |
| `LongBenchDatasetAdapter` | LongBench JSONL | answer |

### 3. 基准测试运行器 (`arks/benchmark/runner.py`)

`BenchmarkRunner` 是核心执行引擎，通过 `SystemAdapter` 协议连接待测系统：

```python
class SystemAdapter(Protocol):
    def prepare_dataset(self, dataset) -> Any: ...   # 构建索引
    def get_retriever(self, dataset) -> Any: ...    # 返回检索器
    def get_answer_runner(self, dataset) -> Callable: ...  # 返回答案生成器
```

评测流程：
```
load_dataset(manifest)
  → adapter.load(manifest) → BenchmarkDataset
  → system.prepare_dataset(dataset)   # 可选异步
  → OfflineEvaluator.evaluate_retrieval()   # task=retrieval
  → OfflineEvaluator.evaluate_answers()     # task=answer
  → OfflineEvaluator.evaluate()            # task=hybrid
  → BenchmarkDatasetReport
```

## 分层执行模式

CLI `run_public_baseline.py` 支持五种执行模式：

| 模式 | 说明 | API 成本 |
|------|------|---------|
| `--dry-run` | 流式计数文件行数，不加载数据集 | 零 |
| `--validate` | 加载数据集，打印 example/corpus 数量 | 零 |
| `--sample-one` | 随机抽 1 条样本查看 | 低 |
| `--sample-size N` | 随机抽 N 条执行评测 | 低 |
| `--full` | 完整评测（构建索引，执行全部样本） | 高 |

## 内置基线系统 (`baseline_system.py`)

`BaselineSystemAdapter` 实现了一套轻量级基线，用于快速验证评测流程：

### 检索器

| 检索器 | 策略 | 特点 |
|--------|------|------|
| `BM25Retriever` | 词项匹配 | 支持中英文/CJK 分词 |
| `SentenceEmbeddingRetriever` | 语义向量 | 支持缓存，支持批量编码 |
| `HybridRetrieverForBaseline` | RRF 融合 | BM25 + Semantic，k=60 |

### 答案运行器

| 运行器 | 适用数据集 | 策略 |
|--------|-----------|------|
| `QasperAnswerRunner` | qasper_en | 返回 title + abstract |
| `LongBenchAnswerRunner` | longbench_multifieldqa_zh | 返回 context 原文 |

## 评测指标

由 `OfflineEvaluator` 计算：

| 指标 | 说明 |
|------|------|
| `recall@k` | 前 k 个结果中包含正确答案的比例 |
| `mrr@k` | 首个正确答案排名的倒数均值 |
| `ndcg@k` | 折扣累积收益（考虑排名位置） |
| `answer_hit_rate` | 答案包含 gold_answer_contains 的比例 |

## 公开基线数据集

| 数据集 | 语言 | 任务 | 默认模式 |
|--------|------|------|---------|
| `beir_scifact_en` | EN | retrieval | full |
| `beir_hotpotqa_en` | EN | retrieval | dry_run |
| `miracl_zh` | ZH | retrieval | dry_run |
| `dureader_retrieval_zh` | ZH | hybrid | dry_run |
| `qasper_en` | EN | answer | smoke_test |
| `longbench_multifieldqa_zh` | ZH | answer | full |

## 使用示例

```bash
# 流式计数（零成本）
python benchmarks/run_public_baseline.py --dataset scifact --dry-run

# 验证数据集加载
python benchmarks/run_public_baseline.py --dataset miracl_zh --validate

# 单条样本查看
python benchmarks/run_public_baseline.py --dataset qasper --sample-one --seed 42

# 完整套件（按数据集默认模式）
python benchmarks/run_public_baseline.py --suite

# 全套完整评测
python benchmarks/run_public_baseline.py --suite --full --force

# 指定策略运行
python benchmarks/run_public_baseline.py --dataset scifact --full --strategy bm25

# 下载数据集
./venv/bin/python benchmarks/download_public_baselines.py --datasets miracl_zh qasper_en
```

## 下载脚本

`download_public_baselines.py` 将 HuggingFace 缓存数据标准化导出到 `benchmarks/data/`：

- 原始下载缓存 → `benchmarks/.downloads/` 和 `benchmarks/.hf_probe/`
- 标准化数据 → `benchmarks/data/`
