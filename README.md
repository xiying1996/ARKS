# ARKS: Adaptive Reasoning Knowledge System

> 自适应推理知识系统：通过多层索引结构与 LLM 状态机，在回答质量、响应延迟与计算成本之间取得动态平衡。

---

## 1. 设计理念

- **分层路由**：根据问题复杂度动态分配资源，兼顾速度与质量。
- **索引驱动**：树/图结构组织知识，支持高效检索与递归推理。
- **状态机控制**：闭环评估与自适应升级，确保答案可靠且成本可控。
- **模型编排**：多模型协作，按需调用，最大化性价比。

---

## 2. 总体架构图

```mermaid
graph TD
    UserQuery[用户查询]
    Router[Router<br>意图分类]
    Index[Index Layer<br>树/图索引]
    Executor[Execution Layer<br>路径搜索/答案生成]
    Evaluator[Control Layer<br>质量评估/决策]
    Storage[存储接口<br>IndexStore/JSON]

    UserQuery --> Router
    Router -->|L1/L2/L3| Executor
    Executor --> Index
    Index --> Storage
    Executor --> Evaluator
    Evaluator -->|STOP/RETRY/UPGRADE| Router
    Evaluator -->|输出答案| UserQuery
```

---

## 3. 运行流程

1. **Router**：意图分类，分配初始检索等级（L1/L2/L3）。
2. **Executor**：按等级选择检索/推理路径，生成候选答案。
3. **Evaluator**：评估答案质量，决定是否终止、重试或升级。
4. **闭环控制**：若未达标，自动重写 Query 或提升检索深度。

---

## 4. 关键模块

- **IndexStore**：抽象存储接口，支持节点查询与全文/向量检索。
- **StrategyExecutor**：实现 L1（向量检索）、L2（树导航）、L3（多路径融合）等策略。
- **Evaluator**：基于 LLM 评估答案的忠实度与完备性，输出决策建议。
- **MainLoop**：主循环，串联各模块，确保流程闭环。

---

## 5. 成本效益公式

$$
U = B(\text{Quality}) - \lambda \cdot (C_{tokens} + \Delta \text{Latency})
$$

- $B(\text{Quality})$：答案质量得分
- $\lambda$：成本敏感度
- $C_{tokens}$：消耗的 Token 数
- $\Delta \text{Latency}$：额外延迟

---

## 6. 快速上手

1. 准备知识数据，转为 JSON 树结构。
2. 实现 IndexStore，支持节点与检索接口。
3. 编写 StrategyExecutor，完成多级检索与推理。
4. 配置 Evaluator Prompt，确保输出 JSON 格式评估。
5. 构建 MainLoop，实现闭环控制。

---

> 详细开发文档见 doc/ 目录。
 