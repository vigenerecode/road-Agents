# 大厂面试作战手册

## 总体判断

2026 年大厂 Agent 面试已经从“会不会调大模型 API”转向“能不能设计一个稳定、可观测、可评估、可治理的 Agent 系统”。

你的项目应该围绕这句话讲：

> 问诊主链路用 Workflow 保证确定性，知识问答层用 Tool Registry + ReAct Runner 处理动态工具选择，再用 trace/replay、SQL 安全网关、异常隔离和失败降级做后端治理。

## 字节风格

字节通常更关注工程细节、ReAct 实现、异常处理和评估。

### 高频追问

1. 你这个项目到底有没有 ReAct loop？
2. Thought、Tool Call、Observation 怎么组织？
3. tool 返回失败后怎么处理？
4. 怎么防止 Agent 死循环？
5. RAG 结果怎么评估？
6. 你怎么证明不是简单调包？

### 推荐回答

```text
问诊主链路不是 ReAct，而是 StateGraph Workflow，因为医疗问诊需要确定性。ReAct 放在 Knowledge Agent 里：模型先根据 ToolSpec 选择 DocRAG、GraphRAG、NL2SQL 或处方审核，再把工具返回作为 Observation 回填模型上下文，继续判断是否需要换工具或生成最终回答。trace 只记录脱敏运行元数据。失控控制包括 max_steps、重复调用检测、工具失败换路由和 SQL 安全拦截。
```

### 要准备的代码点

- `ToolSpec`
- `ToolResult`
- `react_runner.py`
- trace JSONL
- `max_steps`
- 重复调用检测
- 失败换路由逻辑

## 腾讯风格

腾讯通常更关注协议、边界、MCP/A2A/Skills、Memory 和系统抽象。

### 高频追问

1. Workflow 和 Agent 有什么区别？
2. MCP、Function Calling、Skills、A2A 的区别是什么？
3. 你的 Tool Registry 和 MCP 有什么关系？
4. 长短期记忆怎么设计？
5. 多用户状态怎么隔离？
6. 工具权限怎么控制？

### 推荐回答

```text
Function Calling 是模型输出工具调用参数的机制，MCP 是工具接入协议，Skills 更像可复用能力说明，A2A 是 Agent 间通信方向。当前项目不是完整 MCP Server，而是 MCP-style Tool Registry：每个工具有 name、description、input_schema、output_schema、permission、timeout、retry、fallback 和结构化错误。后续可以把这层映射成 MCP tools/list 和 tools/call。
```

### 要准备的代码点

- 工具注册表。
- 工具权限字段。
- 输入输出 schema。
- Redis `session_id` / `user_id` 隔离。
- ChromaStore namespace 与跨用户隔离。
- trace 中关联 session。

## 阿里风格

阿里通常更关注架构分层、业务落地、Trade-off 和生产瓶颈。

### 高频追问

1. Tools、Workflow、Agent 三层怎么分？
2. 为什么不做完全自由的 Agent？
3. 这个项目最大工程难点是什么？
4. 如果线上工具超时怎么办？
5. 如果 RAG 检索不到证据怎么办？
6. 如果要扩展新 Worker，怎么复用工具？

### 推荐回答

```text
我把系统分成三层：Tool 是原子能力，比如 DocRAG、GraphRAG、NL2SQL；Workflow 是确定性流程，比如问诊状态机；Agent 是基于状态和工具反馈做动态选择的执行层，比如 Knowledge Agent。医疗问诊不适合完全自由 Agent，所以主流程用 StateGraph 控制，工具选择交给 ReAct Runner。
```

### 要准备的代码点

- Supervisor / Worker 分层。
- StateGraph 节点和条件边。
- Knowledge 路径的 Tool Registry、角色过滤与安全边界。
- fallback 和异常隔离。
- trace/replay。

## 最容易被问穿的问题

### 1. 多 Agent 是不是自主协商？

推荐回答：

```text
当前不是多 Agent 自主协商，而是 Supervisor / Worker 分层调度。Tool Registry 已落在 Knowledge 路径，其他 Worker 仍未统一复用。A2A、多 Agent 投票和冲突仲裁不在当前版本里。
```

### 2. 你有没有真正实现 MCP？

推荐回答：

```text
当前不是完整 MCP Server，而是 MCP-style 工具边界。它把工具 schema、权限、超时、重试、fallback 和结构化错误先统一起来，后续可以自然映射到 MCP。
```

### 3. 为什么 ReAct 不放到整个问诊流程？

推荐回答：

```text
医疗问诊主流程需要确定性，比如急症识别、症状标准化、置信度追问和结论落库，这些不适合让模型自由跳转。ReAct 更适合放在 Knowledge Agent 层，用于动态选择 RAG、图谱、SQL 和处方审核工具。
```

### 4. trace/replay 有什么价值？

推荐回答：

```text
Agent 最大的问题是黑盒。当前 trace v2 记录节点、工具枚举、耗时、状态、错误类型、重试、降级和证据计数，不保存患者原文、Thought、参数、Observation 或答案。它仍能用于定位工具超时、重复调用、空证据和降级路径。
```

### 5. Benchmark 怎么做？

推荐回答：

```text
当前已实现离线 fixture Benchmark 框架，但它不是生产质量 baseline。完整评估应拆成三层：检索看 Recall/Precision，生成看 Faithfulness/Relevancy，Agent 轨迹看工具成功率、平均 step 数、超时率和 fallback 触发率。没有真实索引标签和版本化结果前不写提升百分比。
```

## 面试白板架构

```mermaid
flowchart TD
    U["用户"] --> API["FastAPI Chat API"]
    API --> R{"Redis 会话标记"}
    R -->|"问诊中"| INQ["StateGraph 问诊子图"]
    R -->|"新任务"| SUP["Supervisor"]
    SUP --> WK["Worker 层"]
    WK --> KNOW["Knowledge Agent"]
    KNOW --> REACT["ReAct Tool Runner"]
    REACT --> REG["MCP-style Tool Registry"]
    REG --> DOC["DocRAG"]
    REG --> GRAPH["GraphRAG"]
    REG --> SQL["NL2SQL"]
    REG --> RX["处方审核"]
    REACT --> TRACE["trace/replay"]
    REACT --> CRITIC["规则 Evidence Gate / 独立 Critic"]
    INQ --> MEM["Redis Checkpointer + ChromaStore"]
```

## 最后一段总结

```text
我的项目重点不是把所有逻辑都交给模型，而是做可控 Agentic Workflow：确定性路径放 Workflow，动态工具选择放 Knowledge Agent，工具能力通过 Registry 标准化，执行过程通过 trace/replay 可观测，安全边界通过 SQL 网关、超时、异常隔离和失败降级保证。
```
