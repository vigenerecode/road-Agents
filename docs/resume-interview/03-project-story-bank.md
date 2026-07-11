# 项目故事库

## 故事 1：为什么不是完全自由 Agent

### 简短回答

```text
医疗问诊不适合完全自由 Agent。模型如果自由决定所有步骤，可能跳过急症识别、重复追问、路由到错误 Worker，或者在证据不足时直接回答。所以我的设计是：问诊主流程用 StateGraph 保证确定性，知识问答层用 ReAct Runner 做动态工具选择。
```

### STAR 讲法

- 背景：多轮问诊需要连续状态和安全边界。
- 任务：避免 Supervisor 每轮重新判断导致路由漂移。
- 行动：用 Redis 会话标记让问诊中的请求直达问诊子图。
- 结果：多轮对话状态更稳定，减少重复意图识别。

## 故事 2：Redis 会话标记

### 讲法

```text
Supervisor 适合新任务入口，但不适合每一轮问诊都重新判断。用户在问诊中回答“有点发烧”，Supervisor 可能误判为知识问答或药物咨询。我用 Redis 标记当前 session 是否处于问诊中，如果是，就绕过 Supervisor 直接进入问诊子图。
```

### 追问

问：用户中途切换话题怎么办？

答：

```text
可以加中断识别和显式退出机制。如果用户明确说“不问诊了”，清掉 Redis 标记；如果只是模糊输入，则优先保持问诊状态，避免误跳转。
```

## 故事 3：StateGraph 多轮工作流

### 讲法

```text
我把问诊拆成 9 个业务节点和 1 个 dispatcher，状态里保存 symptoms、normalized_symptoms、denied_symptoms、candidate_diseases、confidence、round_count 等字段。每个节点只更新结构化状态，条件边根据置信度和轮次决定继续追问还是输出结论。
```

### 价值

- 状态可追踪。
- 失败点可定位。
- 适合恢复。
- 避免 Prompt-only 问诊失控。

## 故事 4：Tool Registry

### 讲法

```text
我已在 Knowledge 路径把 DocRAG、GraphRAG、NL2SQL、多通道融合和处方审核封装为 ToolSpec，包括 name、description、input_schema、output_schema、permission、timeout、retry、fallback。Knowledge ReAct Runner 面向统一工具契约，而不是直接依赖具体实现。
```

### 面试价值

- 能回答工具 schema 怎么设计。
- 能回答失败重试怎么做。
- 能回答后续如何迁移 MCP。
- 能回答未来如何让其他 Worker 复用工具；当前 Registry 只落在 Knowledge 路径。

## 故事 5：ReAct Tool Runner

### 讲法

```text
我不把问诊主流程做成 ReAct，而是在 Knowledge Agent 中加 ReAct Runner。它先根据工具描述选择工具，调用后把结果作为 Observation，再判断是否继续换工具或生成最终答案。这样既有动态工具选择，又不会破坏问诊主流程的确定性。
```

### 失控控制

- `max_steps`。
- 重复工具调用检测。
- 工具失败换路由。
- SQL 安全拒绝后不允许绕过。
- 规则型 Evidence Critic 判定工具证据是否足够；独立 Critic 仍处于已确认设计阶段。

## 故事 6：双层记忆

### 讲法

```text
短期记忆由 Redis Checkpointer 负责，解决当前会话恢复；长期记忆由 ChromaStore 实现 LangGraph BaseStore 风格的跨会话语义存储，保存高置信问诊结论和长期事实。下次问诊前按当前问题召回并做 score 过滤与日期衰减，但长期记忆只作为弱上下文，不覆盖当前证据。
```

### 追问

问：历史记忆和当前输入冲突怎么办？

答：

```text
当前输入和工具证据优先，长期记忆只做加权参考。每条记忆需要 timestamp、source、confidence 和 namespace，避免污染。
```

## 故事 7：后端治理

### 讲法

```text
我把 Agent 工具调用当成后端服务链路治理。每个工具都有超时、异常隔离、指数退避重试、失败降级和结构化错误。trace/replay 只记录白名单运行元数据，例如节点、工具、状态、耗时、错误类型和证据计数，不保存原始参数、患者内容或模型 thought；SQL 通过安全网关限制 SELECT-only、敏感字段和 LIMIT。
```

### 后端面试加分点

- 超时不会拖垮 API。
- 异常不会击穿 Agent loop。
- fallback 可解释。
- trace 可复盘。
- SQL 安全有多层防线。

## 故事 8：Benchmark

### 讲法

```text
我先实现了一个纯离线 Benchmark MVP，用 12 条 fixture 验证工具选择、权限、timeout、fallback、规则合规和 P50/P95 报告链路。fixture 不是系统 baseline；下一步会为独立 Critic 增加人工标注 action/risk/must_block 数据。真实检索指标仍要等固定文档索引和 relevance 标签。
```

### 追问

问：为什么不仅用 RAGAS？

答：

```text
RAGAS 只覆盖部分检索和生成质量，Agent 系统还要看工具选择、权限违规、失败降级、循环次数和 Critic 误拦截。因此项目先用确定性指标和 trace 建立可解释的 fixture 框架；以后接 LLM judge 时还要保留人工校准和偏差检查。
```

## 一分钟项目介绍

```text
天宫 AI 是一个 Agentic Workflow 与 Tool-Augmented RAG 系统。问诊主链路用 Redis 会话标记和 StateGraph 保证多轮状态连续；知识层通过 MCP-style Tool Registry 把 DocRAG、GraphRAG、NL2SQL、处方审核封装成工具，再由 Knowledge Agent 的 ReAct Runner 动态选择工具；执行过程用脱敏 trace/replay 记录工具名、状态、耗时、错误类型和证据数量，并通过 SQL 安全网关、异常隔离和失败降级保证稳定性。
```

## 架构图

```mermaid
flowchart TD
    U["用户"] --> API["FastAPI API"]
    API --> R{"Redis 会话标记"}
    R -->|"问诊中"| G["StateGraph 问诊流程"]
    R -->|"新任务"| S["Supervisor"]
    S --> W["Worker 层"]
    W --> K["Knowledge Agent"]
    K --> RR["ReAct Tool Runner"]
    RR --> TR["Tool Registry"]
    TR --> D["DocRAG"]
    TR --> GR["GraphRAG"]
    TR --> N["NL2SQL"]
    TR --> P["处方审核"]
    RR --> T["trace/replay"]
    RR --> E["规则 Evidence Gate（独立 Critic 仅设计）"]
    G --> M["Redis Checkpointer + ChromaStore"]
```
