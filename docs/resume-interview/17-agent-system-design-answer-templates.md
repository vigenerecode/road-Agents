# Agent 系统设计答题模板

## 通用回答顺序

系统设计题建议按以下顺序回答：

1. 明确用户、任务、风险和 SLO。
2. 区分确定性 Workflow 与动态 Agent。
3. 设计工具、数据、状态和记忆。
4. 设计安全、权限、超时、重试和降级。
5. 设计 Trace、Eval、Guardrail。
6. 最后谈扩容、成本和迭代路线。

## 题 1：设计生产级企业知识库 Agent

### 架构

```text
API/Auth -> Session/Router -> Agent Runtime -> Tool Registry
                                      -> Doc RAG
                                      -> Structured Query
                                      -> Business API
Ingestion -> Parse/Chunk/Embed -> Index + Metadata + ACL
Runtime -> Evidence Gate -> LLM -> Citation -> Output Guardrail
Trace/Eval/Feedback 贯穿全链路
```

### 必答点

- 文档版本、租户和 ACL 必须随检索下推。
- Hybrid/Rerank 是否使用由评测决定。
- 无证据时拒答，不让模型补全事实。
- 线上监控召回、回答、延迟、成本和权限违规。

## 题 2：设计生产级 Agent Runtime

### 核心组件

- Structured State。
- Policy/ReAct Runner。
- Tool Registry 和 Executor。
- Checkpoint/Memory。
- Budget Manager。
- Deterministic Gate。
- Trace/Replay。
- Eval Harness。

### 可靠性

- max_steps、deadline、Token 和成本预算。
- 重复调用检测。
- 错误分类后再重试。
- 写工具幂等与人工确认。
- 失败时返回部分结果或安全降级。

## 题 3：设计模型网关

### 路由维度

- 任务类型。
- 上下文长度。
- 是否需要 Tool Calling/Structured Output。
- 延迟和成本预算。
- 数据合规和地域。
- 模型健康状态。

### 状态机

```text
closed -> 错误率/超时率超阈值 -> open
open -> 冷却时间到 -> half-open
half-open -> 探测成功 -> closed
half-open -> 探测失败 -> open
```

### 不能忽略

结构化解析失败、空响应、质量 Gate 失败和成本超预算也属于模型失败，不只是 HTTP 5xx。

## 题 4：设计安全 NL2SQL

### 多层防线

1. 只暴露允许的 schema 和字段。
2. 生成后使用 AST/解析器校验 SELECT-only。
3. 敏感字段和表 denylist/allowlist。
4. 自动 LIMIT 和执行超时。
5. 只读数据库账号。
6. 结果行数、字段和脱敏限制。
7. 审计与 trace。

### 追问

Prompt 约束不是安全边界；模型被拒绝后也不能通过改写继续尝试绕过。

## 题 5：设计长期记忆系统

### 分层

- Working/short-term：当前任务状态和 checkpoint。
- Episodic：带时间的历史事件和任务经验。
- Semantic：相对稳定的事实和偏好。

### 数据流

```text
任务完成 -> 写回 Gate -> 摘要/结构化 -> 去重 -> 持久化
新任务 -> 查询构造 -> namespace/ACL -> 召回 -> 阈值/衰减 -> 注入 State
```

### 安全

- 当前输入和可信证据优先。
- 支持删除、更正和来源追踪。
- 客户端 ID 不能替代认证身份。

## 题 6：设计 Agent 评测系统

### 三层指标

| 层 | 指标示例 |
| --- | --- |
| 检索 | Recall@K、MRR、NDCG、Context Precision |
| 生成 | Faithfulness、Relevancy、引用覆盖、拒答正确率 |
| 轨迹 | 工具选择准确率、step 数、重复调用、超时、fallback、成本 |

### 流程

- Golden Set 版本化。
- 确定性断言优先。
- LLM-as-Judge 与人工样本校准。
- PR/发布前回归门禁。
- 线上 bad case 脱敏回流。

## 题 7：设计可观测 Agent 服务

### Trace

记录受控元数据：trace_id、step、node、tool、latency、status、error_type、retry、fallback、evidence_count。敏感输入、Thought、参数和答案不默认落盘。

### Metrics

- 请求成功率和延迟。
- 模型/工具错误率。
- 工具超时和 fallback 率。
- 平均 step 和 Token/成本。
- 空证据和安全降级率。

### Logs

只记录稳定事件码和脱敏上下文；公开错误只返回 code/message/trace_id。

## 题 8：设计高并发 Tool Calling 平台

### 核心点

- Tool Registry 与版本管理。
- 按工具隔离的并发池和信号量。
- 全局 deadline 和工具级 timeout。
- 幂等读重试，写操作幂等键。
- 熔断、half-open 探测和 fallback。
- 队列、优先级和背压。
- 统一 trace 和调用审计。

## 题 9：设计医疗问诊 Agent

### 原则

- 急症和硬规则前置。
- 问诊主链路 Workflow 化。
- 知识检索工具化。
- 无证据拒答。
- 高风险建议人工升级。
- 记忆只作弱上下文。
- 全链路隐私和审计。

### 回答亮点

```text
我不会让一个自由 Agent 直接做诊断。模型负责症状抽取、工具选择和解释，确定性代码负责急症识别、权限、状态收敛、证据 Gate 和安全响应。
```

## 题 10：设计 AI 全栈流式应用

### 前端

- SSE 增量渲染。
- session 状态和请求取消。
- 错误事件和重连。
- 来源引用和安全提示。
- 只展示可公开工具元数据，不展示 Thought。

### 后端

- 流内错误协议。
- 代理缓冲关闭。
- trace_id 贯穿。
- 断线后的任务取消或续接。
- CORS、鉴权和限流。

## 结尾模板

```text
我会先落一个可控、可观测、可评估的单 Agent/Workflow 系统，再根据真实复杂度升级多 Agent、MCP 或 Hybrid Retrieval。架构复杂度应该由业务和评测数据驱动，而不是由技术名词驱动。
```
