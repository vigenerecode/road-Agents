# Agentic 改造实现计划

> **历史文档说明（2026-07-11）：** 这是 2026-07-06 的初始设计，P0-P4 的大部分内容后来已经实现，P6/P7 编号也已被重新定义。不要再按本文执行。当前路线以 [`09-current-audit-and-improvement-plan.md`](./09-current-audit-and-improvement-plan.md)、[`11-local-p6-p8-roadmap.md`](./11-local-p6-p8-roadmap.md) 和独立 Critic 设计为准。

## 当前状态

状态：历史方案，已被后续实现和新路线替代。

本文仅保留早期设计背景；已完成状态请查 `08-implementation-log.md`。

## 改造目标

把当前项目从“医疗问诊流程 + 多路 RAG 骨架”升级成更适合 AI 全栈和后端岗位面试的 **可控 Agentic Workflow 系统**。

核心目标不是追求完全自由的 Autonomous Agent，而是在 LangGraph / FastAPI / Redis / Neo4j / Chroma / PostgreSQL 基础上补齐这 5 个能力：

1. Redis 会话标记 + StateGraph 多轮工作流。
2. 面向 Supervisor / Worker 的 MCP-style Tool Registry。
3. Knowledge Agent ReAct Tool Runner。
4. Redis Checkpointer + ChromaStore 双层记忆闭环。
5. Agent 后端治理：超时、异常隔离、失败降级、trace/replay、SQL 安全网关。

## 最终简历目标

```text
1. 设计 Redis 会话标记 + StateGraph 多轮工作流：多轮问诊期间直达问诊子图，绕过 Supervisor 重复意图识别；
   以 9 节点 / 3 动态入口状态机实现急症识别、症状标准化、置信度追问与结论落库，解决路由漂移和状态断裂问题。

2. 构建面向 Supervisor / Worker 架构的 MCP-style Tool Registry，将 DocRAG / GraphRAG / NL2SQL / 处方审核封装为
   结构化工具，统一 tool schema、权限、超时、指数退避重试、降级和结构化错误格式，支持不同 Worker 复用同一工具层。

3. 在 Knowledge Agent 中实现 ReAct Tool Runner，根据问题类型动态执行 Thought -> Tool Call -> Observation
   -> Next Action 循环，并通过 max_steps、重复调用检测、工具失败换路由控制 Agent loop 失控风险。

4. 实现双层记忆机制：Redis Checkpointer 支持短期会话恢复，自研 ChromaStore 实现 LangGraph BaseStore 风格协议，
   支持长期记忆语义检索，形成问诊结论写入 -> 下次问诊召回加权的记忆闭环。

5. 补齐 Agent 后端治理：工具超时、异常隔离、失败降级、trace/replay、Redis 会话恢复与 SQL 安全网关，
   记录每轮工具选择、参数、耗时、Observation 和失败原因，提升多工具调用链路的可观测性和稳定性。
```

## 关键取舍

### 要做

- Tool Registry：这是从“函数集合”升级到“Agent 工具基础设施”的关键。
- ReAct Runner：只放在 Knowledge Agent，不改问诊主流程。
- Trace/Replay：优先级高，后端和大厂 Agent 面试都吃这一点。
- Evidence Critic：用证据检查替代泛泛的 Reflector，更容易落地和测试。
- 后端治理：超时、重试、降级、异常隔离、SQL 安全网关。

### 暂不做

- 多 Agent 自主协商。
- A2A 协议。
- 多 Agent 投票或冲突仲裁。
- 完整 Planner / Executor / Critic / Reflector 大框架。
- 完整 MCP Server。
- LoRA / QLoRA / 微调。

原因：这些能力占简历空间大、实现成本高、容易被追问细节。当前阶段更适合先把 Tool Registry、ReAct、Trace 和后端治理做扎实。

## 阶段 P0：链路稳定与硬伤修复

### 目标

先保证现有问诊和知识链路能跑，避免后续改造叠在不稳定基础上。

### 任务

1. 修复 `get_llm()` 签名
   - 位置：`src/core/config.py`
   - 目标：支持 `get_llm(temperature=...)`。

2. 修复 NL2SQL 未定义变量
   - 位置：`src/agents/knowledge/nl2sql.py`
   - 目标：消除 `validated` 未定义问题，确保执行的是校验后的 SQL。

3. 修复处方审核异常隔离
   - 位置：`src/agents/knowledge/prescription_review.py`
   - 目标：单个检查失败时返回结构化错误，不拖垮整体处方审核。

4. 修复或补充 smoke test
   - 问诊主链路至少能走通。
   - Knowledge Agent 至少能调用一个工具。
   - NL2SQL 安全拦截有测试。

### 验收标准

- 普通问诊输入不崩溃。
- Knowledge Agent 能返回至少一个工具结果。
- 处方审核能返回部分成功、部分失败的结构化结果。

## 阶段 P1：MCP-style Tool Registry

### 目标

把 DocRAG / GraphRAG / NL2SQL / 处方审核从散落能力统一封装成结构化工具层。

这一步是第 2 条简历的核心。

### 建议新增文件

- `src/agents/knowledge/tool_registry.py`
- `src/agents/knowledge/tool_specs.py`
- `src/agents/knowledge/tool_executor.py`

### 建议改造文件

- `src/agents/knowledge/tools.py`
- `src/agents/workers/knowledge_agent.py`

### ToolSpec 设计

```python
from dataclasses import dataclass
from typing import Any, Literal

ToolPermission = Literal["read", "write", "high_risk"]

@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    permission: ToolPermission = "read"
    timeout_seconds: float = 10.0
    max_retries: int = 0
    retry_backoff_base: float = 0.5
    fallback_tools: tuple[str, ...] = ()
```

### ToolResult 设计

```python
@dataclass
class ToolResult:
    ok: bool
    tool_name: str
    content: Any = None
    sources: list[dict[str, Any]] | None = None
    error_type: str | None = None
    error_message: str | None = None
    latency_ms: int | None = None
    retry_count: int = 0
```

### 首批注册工具

| 工具名 | 能力 | 权限 | 超时 | 降级 |
| --- | --- | --- | --- | --- |
| `doc_rag_search` | 文档 RAG 检索 | read | 10s | `graph_rag_search` |
| `graph_rag_search` | Neo4j GraphRAG | read | 10s | `doc_rag_search` |
| `nl2sql_query` | 结构化 SQL 查询 | read | 8s | 无 |
| `prescription_review` | 处方审核 | high_risk | 15s | 无 |

### 实现要点

- 不允许 LLM 调用未注册工具。
- 每次工具调用都做参数 schema 校验。
- 工具异常必须转成 `ToolResult(ok=False)`，不要把原始异常抛给 Agent loop。
- 对只读工具支持指数退避重试。
- 对高风险工具默认不自动重试。
- 降级工具只能来自 `fallback_tools` 白名单。

### 测试点

- 未知工具名被拒绝。
- 缺少必填参数被拒绝。
- 工具超时返回结构化错误。
- 只读工具失败后按指数退避重试。
- 降级工具被正确调用。

### 面试讲法

> 我把 RAG、GraphRAG、NL2SQL、处方审核统一成 ToolSpec，包含 schema、权限、超时、指数退避重试、降级和结构化错误。这样 Knowledge Agent 不直接依赖具体函数，而是通过工具注册中心调度能力；后续如果要接 MCP Server，只需要把这层 ToolSpec 映射成 MCP tools/list 和 tools/call。

## 阶段 P2：Trace / Replay 骨架

### 目标

在 ReAct Runner 复杂化前先补可观测性，保证后续每一步工具选择、参数、耗时、失败原因都能复盘。

这一步支撑第 5 条简历。

### 建议新增文件

- `src/infra/agent_trace.py`
- `src/agents/knowledge/trace_types.py`
- `scripts/replay_trace.py`

### TraceEvent 设计

```python
from dataclasses import dataclass
from typing import Any

@dataclass
class AgentTraceEvent:
    trace_id: str
    session_id: str | None
    user_id: str | None
    step: int
    node: str
    thought: str | None
    tool_name: str | None
    arguments: dict[str, Any] | None
    observation_summary: str | None
    latency_ms: int | None
    status: str
    error_type: str | None
```

### 存储方式

第一版建议用 JSONL：

```text
data/traces/{trace_id}.jsonl
```

后续可以迁移到 PostgreSQL、LangSmith、Langfuse 或 OpenTelemetry。

### replay 输出示例

```text
Trace: 20260709-knowledge-001
Step 1: doc_rag_search, success, 820ms
Step 2: evidence_critic, insufficient, suggested graph_rag_search
Step 3: graph_rag_search, success, 640ms
Step 4: final_answer, groundedness=0.82
```

### 测试点

- 每次工具调用写入一条 trace。
- 失败工具写入 `error_type`。
- replay 脚本能按 step 顺序输出。
- trace 能关联 `session_id` 和 `user_id`。

### 面试讲法

> 我给 Agent 工具调用链加了 trace/replay。每一步记录 tool、args、Observation、latency、status、error_type。这样可以复盘为什么选错工具、哪个工具超时、RAG 证据为什么不足，解决 Agent 黑盒调试问题。

## 阶段 P3：Knowledge Agent ReAct Tool Runner

### 目标

让 Knowledge Agent 从“预设并行调用工具”升级为“基于问题动态选择工具”。

注意：只改 Knowledge Agent，不把问诊主链路改成自由 ReAct。问诊主链路继续由 StateGraph 保证确定性。

### 建议新增文件

- `src/agents/knowledge/react_runner.py`
- `src/agents/knowledge/prompts.py`

### 建议改造文件

- `src/agents/workers/knowledge_agent.py`

### 循环结构

```text
用户问题
-> 加载可用工具列表
-> LLM 生成下一步 action
-> 校验工具名和参数
-> 执行工具
-> 记录 Observation
-> Evidence Critic 判断证据是否足够
-> 继续下一步或生成最终回答
```

### Action JSON

```json
{
  "thought": "用户问的是药物禁忌关系，需要查图谱。",
  "action": "tool_call",
  "tool_name": "graph_rag_search",
  "arguments": {
    "query": "阿司匹林和华法林是否存在相互作用"
  }
}
```

### Final Answer JSON

```json
{
  "thought": "证据足够，可以回答。",
  "action": "final_answer",
  "answer": "根据检索证据，...",
  "sources": []
}
```

### 失控控制

- `max_steps=4`
- 同一工具 + 同一参数重复两次则停止。
- 所有候选工具失败则停止。
- Evidence Critic 判断证据足够则停止。
- SQL 安全网关拒绝后，不允许通过改写绕过安全规则。

### 工具选择建议

- 关系、禁忌、症状-疾病关联：优先 GraphRAG。
- 指南、说明书、文档解释：优先 DocRAG。
- 结构化记录、统计、精确字段：优先 NL2SQL。
- 处方、用药风险：优先处方审核。

### 测试点

- 关系类问题选择 GraphRAG。
- 文档类问题选择 DocRAG。
- 结构化查询选择 NL2SQL。
- 工具失败后能换路由。
- 重复调用能被阻断。

### 面试讲法

> 我没有把医疗问诊主流程改成自由 ReAct，因为安全敏感场景需要确定性；我只在 Knowledge Agent 中实现 ReAct Tool Runner，让模型根据 ToolSpec 动态选择 DocRAG、GraphRAG、NL2SQL、处方审核等工具，并通过 max_steps、重复调用检测和失败换路由控制 Agent loop。

## 阶段 P4：Evidence Critic

### 目标

补齐“证据是否足够支撑答案”的判断，让系统不是检索到什么就直接回答。

这一步支撑 groundedness、幻觉检测、失败换路由。

### 建议新增文件

- `src/agents/knowledge/evidence_critic.py`

### EvidenceDecision 设计

```python
@dataclass
class EvidenceDecision:
    sufficient: bool
    groundedness: float
    missing_evidence: list[str]
    suggested_next_tool: str | None = None
    warning: str | None = None
```

### 第一版规则

- 没有来源证据：证据不足。
- groundedness 低于阈值：追加警示或换工具。
- DocRAG 证据弱且问题是关系类：建议 GraphRAG。
- GraphRAG 失败但问题可从说明书回答：建议 DocRAG。
- NL2SQL 被安全网关拦截：不允许绕过，直接安全降级。

### 实现策略

第一版先做规则型 Critic，不急着上 LLM-as-judge。

原因：

- 更稳定。
- 更容易测试。
- 更适合后端岗位讲工程控制。

后续可以再加 LLM-as-judge，用于 RAGAS 或 Benchmark。

### 测试点

- 空来源返回证据不足。
- 低 groundedness 返回 warning。
- GraphRAG 失败后建议 DocRAG。
- SQL 安全拦截后不继续绕过。

### 面试讲法

> 我没有泛泛做 Reflector，而是做 Evidence Critic。它基于来源、groundedness、工具状态判断证据是否足够；证据不足时触发二次检索或降级提示。这比让 LLM 自我反思更可控，也更容易测试。

## 阶段 P5：后端治理

### 目标

把 Agent 工具调用当成后端服务链路治理，补齐稳定性、可观测性和安全边界。

### 任务

1. 工具超时
   - 每个工具由 executor 包装超时。
   - 超时返回 `ToolResult(ok=False, error_type="Timeout")`。

2. 异常隔离
   - 工具内部异常不击穿 ReAct Runner。
   - 并行检查返回部分成功、部分失败。

3. 指数退避重试
   - 只读工具允许重试。
   - 高风险工具不默认重试。
   - 重试次数写入 trace。

4. 失败降级
   - 只使用 ToolSpec 中声明的 fallback。
   - 降级原因写入 trace。

5. SQL 安全网关
   - SELECT-only。
   - 敏感字段拦截。
   - LIMIT 注入。
   - 超时控制。
   - 拒绝后不允许 prompt 绕过。

6. Redis 会话恢复
   - trace 关联 `session_id`。
   - Knowledge Agent 调用链能追溯到当前会话。

### 测试点

- 工具超时不导致 API 崩溃。
- 不安全 SQL 被拦截。
- 主工具失败后执行 fallback。
- trace 能看到 retry 和 fallback。
- 并行审核能返回部分结果。

### 面试讲法

> 我把 Agent 工具调用当成后端服务链路治理：每个工具都有超时、异常隔离、指数退避重试、失败降级和结构化错误；SQL 走安全网关；trace 关联 session_id 和每个 tool step，方便排查线上问题。

## 阶段 P6：Benchmark / RAGAS

### 目标

补齐大厂 AI 岗最容易追问的评估闭环。

### 建议新增文件

- `data/evaluation/golden_dataset.json`
- `scripts/eval_rag.py`
- `docs/resume-interview/evaluation-results.md`

### 数据集格式

```json
[
  {
    "query": "我最近肚子疼还拉肚子，可能是什么？",
    "expected_answer": "急性肠胃炎",
    "reference_context": ["腹痛", "腹泻", "急性肠胃炎"],
    "tags": ["symptom", "colloquial"]
  }
]
```

### 指标

- Context Recall
- Context Precision
- Faithfulness
- Answer Relevancy
- 工具调用成功率
- 平均 Agent step 数
- 超时率
- fallback 触发率

### 对照实验

| 实验 | 目的 |
| --- | --- |
| DocRAG only | 文档检索基线 |
| GraphRAG only | 关系查询基线 |
| 多工具固定融合 | 当前基线 |
| ReAct Tool Runner | 动态工具选择收益 |
| Evidence Critic enabled | 幻觉治理收益 |

### 面试讲法

> 我把评估拆成三层：检索看 Context Recall/Precision，生成看 Faithfulness/Answer Relevancy，Agent 轨迹看工具成功率、平均 step 数、超时率和 fallback 触发率。这样不是靠主观 demo 判断效果。

## 可选阶段 P7：混合检索

### 目标

如果时间允许，补 BM25 + 稠密检索 + RRF，增强 RAG 面试含金量。

### 两种路线

路线 A：sidecar BM25

- 用 `rank-bm25` 快速实现。
- 不需要重建 Milvus collection。
- 适合先跑 Benchmark。

路线 B：Milvus sparse vector

- 更像生产方案。
- 需要重建 collection 和 ingestion。
- 成本更高。

建议先做路线 A，拿到评估数据后再考虑路线 B。

## 推荐执行顺序

```text
P0 链路稳定
-> P1 Tool Registry
-> P2 Trace/Replay 骨架
-> P3 Knowledge ReAct Runner
-> P4 Evidence Critic
-> P5 后端治理
-> P6 Benchmark/RAGAS
-> P7 混合检索
```

原因：

- Tool Registry 是 ReAct 的前提。
- Trace 要尽早加，否则后续不好调试。
- Evidence Critic 依赖结构化 ToolResult。
- Benchmark 应该在新链路跑通后做。

## 审核清单

审核时重点看：

- 是否接受“不做多 Agent 自主协商”的取舍。
- 是否接受“先做 MCP-style Tool Registry，不做完整 MCP Server”的取舍。
- 是否接受“ReAct 只放 Knowledge Agent，不动问诊主流程”的取舍。
- 是否接受“第 5 条偏后端治理，而不是继续堆 RAG 功能”的简历策略。

审核通过后再开始实现。
