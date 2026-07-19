# 风险地图与路线图

> **状态说明（2026-07-11）：** 本文的阶段编号和“待实现”判断是早期历史快照。Tool Registry、Trace、ReAct、Memory、Benchmark MVP 和规则 Critic 均已落地；当前 P4/P6-P8 路线以 [`09-current-audit-and-improvement-plan.md`](./09-current-audit-and-improvement-plan.md) 和 [`11-local-p6-p8-roadmap.md`](./11-local-p6-p8-roadmap.md) 为准。

## 可以放心写

| 能力 | 推荐写法 |
| --- | --- |
| Redis 会话标记 | 多轮问诊期间直达问诊子图，绕过 Supervisor 重复意图识别。 |
| StateGraph 问诊流程 | 以 9 节点 / 3 动态入口状态机实现多轮问诊状态流转。 |
| 症状标准化 | LLM 提取、Neo4j 精确匹配、Chroma 向量兜底。 |
| GraphRAG | Schema 注入 NL2Cypher，失败后报错回喂重试。 |
| NL2SQL 安全 | SELECT-only、敏感模式拦截、LIMIT、超时。 |
| Redis Checkpointer | 支持短期会话恢复。 |
| ChromaStore | 支持跨会话语义召回、score 过滤和日期衰减。 |

## 当前状态变化

| 能力 | 审核前安全写法 |
| --- | --- |
| Tool Registry | 已完成，限定 Knowledge 路径。 |
| ReAct Runner | 已完成，Knowledge Worker 默认 react，可显式回滚 framework。 |
| Trace/Replay | 已完成 JSONL 本地追踪。 |
| Evidence Critic | 规则 MVP 已完成；独立 Critic 设计已确认，代码未实现。 |
| Benchmark | fixture MVP 已完成，但不是系统 baseline。 |
| 混合检索 | P5 延期，等待真实索引和 relevance 标签。 |

## 不建议写

| 说法 | 风险 |
| --- | --- |
| 多 Agent 自主协商 | 当前只是 Supervisor / Worker 分层，不是 A2A 或协商。 |
| 完整 MCP Server | 当前计划是 MCP-style Tool Registry，不是完整协议服务。 |
| 生产级 Agent 平台 | trace、eval、tool governance 还未完全落地。 |
| 医生/药师临床验证 | 没有证据不要写。 |
| LoRA/QLoRA 微调 | 仓库没有训练数据、脚本、checkpoint 时不要写。 |
| RAGAS 提升多少百分比 | 没有 golden dataset 和脚本前不要写数值。 |

## 多 Agent 相关风险

可以说：

```text
Supervisor / Worker 分层架构，Knowledge Worker 使用统一 Tool Registry。
```

不要说：

```text
多 Agent 自主协商。
A2A 通信。
投票仲裁。
角色协商。
冲突解决协议。
```

如果面试官追问：

```text
当前版本没有做多 Agent 自主协商。我把重点放在更实用的工具层复用和后端治理：先让 Worker 通过统一 Tool Registry 调用能力，后续如果需要 Agent 间通信，再加 A2A 或消息协议。
```

## 历史推荐补强路线

> 以下 P0-P6 保留用于理解早期设计过程，不再作为执行顺序。当前执行顺序见 `11-local-p6-p8-roadmap.md`。

### P0：链路稳定

- 修复 `get_llm(temperature=...)`。
- 修复 NL2SQL `validated` 未定义。
- 修复处方审核异常隔离。
- 补 smoke test。

### P1：Tool Registry

- `ToolSpec`
- `ToolResult`
- `ToolRegistry`
- `ToolExecutor`
- schema 校验
- 权限、超时、重试、fallback

### P2：Trace/Replay

- `trace_id`
- `session_id`
- step
- tool
- args
- latency
- observation
- error_type
- JSONL 存储
- replay 脚本

### P3：Knowledge ReAct Runner

- strict JSON action。
- `max_steps`。
- 重复调用检测。
- 工具失败换路由。
- final answer 格式。

### P4：Evidence Critic

- 证据为空。
- groundedness 低。
- 来源不足。
- 建议换工具。
- 安全降级。

### P5：后端治理

- 工具超时。
- 异常隔离。
- 指数退避重试。
- SQL 安全网关。
- Redis 会话恢复与 trace 关联。

### P6：Benchmark

- 30-50 条 golden dataset。
- RAGAS 指标。
- 工具成功率。
- 平均 step 数。
- 失败原因分布。

## 最终验收

后续实现完成后，每条简历都应该能拿出：

- 对应代码路径。
- 一条 demo。
- 一条失败处理案例。
- 一个 trace 示例。
- 一个测试或评估结果。

如果某条做不到，就不要写成已完成。
