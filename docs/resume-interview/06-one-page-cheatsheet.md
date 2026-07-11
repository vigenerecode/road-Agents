# 面试速记

## 最佳定位

```text
天宫 AI 是一个 Agentic Workflow 与 Tool-Augmented RAG 系统，不是完全自由的 Autonomous Agent。它用 StateGraph 控制医疗问诊的确定性状态流，用 Knowledge Agent + Tool Registry 处理动态工具选择、知识检索和证据融合。
```

## 30 秒项目介绍

```text
项目底层是 LangGraph 状态机和 Redis 会话路由，保证多轮任务连续、可恢复、可收敛；知识层把 DocRAG、GraphRAG、NL2SQL、处方审核抽象成结构化工具，通过 ReAct Tool Runner 动态选择工具，并用 trace/replay、SQL 安全网关、异常隔离和失败降级治理多工具调用链路。医疗只是落地场景，核心能力是可控 Agentic Workflow 和 Agent 后端治理。
```

## 当前推荐标题

```text
天宫 AI · Agentic Workflow 与 Tool-Augmented RAG 系统
```

后端岗位可用：

```text
天宫 AI · 基于 LangGraph 的状态机编排与 RAG 工具治理系统
```

## 五个核心卖点

1. Redis 会话标记 + StateGraph 多轮工作流，解决路由漂移和状态断裂。
2. MCP-style Tool Registry，统一工具 schema、权限、超时、指数退避重试、降级和结构化错误。
3. Knowledge Agent ReAct Tool Runner，动态执行 Thought -> Tool Call -> Observation -> Next Action。
4. Redis Checkpointer + ChromaStore 双层记忆，支持短期恢复、跨会话召回和日期衰减。
5. Agent 后端治理：工具超时、异常隔离、失败降级、trace/replay、SQL 安全网关。

## 是否要写多 Agent

可以写：

```text
Supervisor / Worker 分层架构，不同 Worker 复用统一 Tool Registry。
```

不要写：

```text
多 Agent 自主协商、A2A 通信、投票仲裁。
```

除非后续真的实现协议和仲裁逻辑。

## 面试官问：这是不是 Agent？

```text
严格讲它不是强自主 Agent，而是可控 Agentic Workflow。医疗问诊需要确定性，所以问诊主链路用 Workflow 保证安全路径和状态收敛；知识问答部分用 ReAct Runner 做动态工具选择，这部分更接近 Agent。
```

## 面试官问：Workflow 和 Agent 怎么分层？

```text
Tool 是原子能力，Workflow 是确定性编排，Agent 是基于状态和工具反馈自主选择下一步。我的项目里，问诊主流程是 Workflow，DocRAG / GraphRAG / NL2SQL / 处方审核是 Tool，Knowledge Agent 负责在工具之间动态选择和汇总证据。
```

## 后续实现顺序

```text
P0 修复链路硬伤
P1 Tool Registry
P2 trace/replay 骨架
P3 Knowledge ReAct Runner
P4 规则 Evidence Critic MVP（完成）
P4+ 独立 Critic（离线/shadow 优先）
P5 Hybrid Retrieval（延期）
P6 去 Milvus与本地依赖收敛
P7 本地运行加固
P8 药物安全演示闭环
```

## 不要轻易说

- 已实现完整自主 Agent。
- 已实现多 Agent 自主协商。
- 已实现生产级 MCP Server。
- 已有医生/药师临床验证。
- RAGAS/Recall/Faithfulness 指标提升多少，但当前只有 fixture 框架，没有真实索引标签和系统 baseline。
- BM25/稠密混合检索已完成，但代码还没落地。

## 面试关键词

- Agentic Workflow
- Supervisor / Worker
- StateGraph
- Redis 会话标记
- Tool Registry
- MCP-style boundary
- ReAct Tool Runner
- max_steps
- 重复调用检测
- 失败换路由
- Redis Checkpointer
- LangGraph BaseStore
- ChromaStore
- trace/replay
- SQL 安全网关
- 异常隔离
- 指数退避重试
- 离线 Benchmark / LLM-as-judge 校准
