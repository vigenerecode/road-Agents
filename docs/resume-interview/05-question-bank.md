# 高频问答库

> 扩展题单见 [`12-2026-chinese-agent-interview-question-list.md`](./12-2026-chinese-agent-interview-question-list.md)，简历五点逐条拷打见 [`13-resume-five-points-deep-dive.md`](./13-resume-five-points-deep-dive.md)，完整介绍话术见 [`14-project-introduction-and-mock-interview.md`](./14-project-introduction-and-mock-interview.md)。

## Agent 与 Workflow

### Q1：这个项目到底是不是 Agent？

严格讲不是完全自由的 Autonomous Agent，而是可控 Agentic Workflow。问诊主流程由 StateGraph 控制，Knowledge Agent 中通过 ReAct Runner 做动态工具选择。

### Q2：为什么不把问诊流程也做成 ReAct？

医疗问诊需要确定性。急症识别、症状标准化、置信度追问、结论落库这些步骤不适合让模型自由跳转。ReAct 更适合放在知识检索层，用来选择 DocRAG、GraphRAG、NL2SQL、处方审核等工具。

### Q3：Workflow、Tool、Agent 怎么分？

Tool 是原子能力，Workflow 是确定性流程，Agent 是基于状态和工具反馈动态选择下一步。项目里问诊是 Workflow，RAG/SQL/处方审核是 Tool，Knowledge Agent 是动态决策层。

### Q4：Supervisor / Worker 是不是多 Agent 协商？

不是。当前是 Supervisor / Worker 分层调度，不是多 Agent 自主协商。Tool Registry 目前重点落在 Knowledge 路径，不能说所有 Worker 都已复用。

## Tool Registry 与 MCP

### Q5：为什么要做 Tool Registry？

因为 ReAct 需要面对稳定的工具契约，而不是散落函数。Tool Registry 统一工具名、描述、输入输出 schema、权限、超时、重试、fallback 和结构化错误。

### Q6：Tool Registry 和 MCP 什么关系？

当前不是完整 MCP Server，而是 MCP-style 边界。ToolSpec 后续可以映射成 MCP 的 tools/list 和 tools/call。

### Q7：MCP、Function Calling、Skills、A2A 区别是什么？

Function Calling 是模型输出工具调用参数的机制。MCP 是工具接入协议。Skills 是可复用能力说明。A2A 是 Agent 间通信方向。

### Q8：工具权限怎么设计？

至少分为 `read`、`write`、`high_risk`。RAG 和查询是 read，处方审核可以标 high_risk，高风险工具默认不自动重试。

### Q9：工具失败怎么处理？

工具失败统一返回结构化 `ToolResult`，包含 `ok`、`error_type`、`error_message`、`latency_ms`、`retry_count`。Agent 根据 fallback 白名单决定是否换工具。

## ReAct Runner

### Q10：ReAct loop 怎么设计？

用户问题进入 Knowledge Agent 后，LLM 输出结构化 Tool Call；系统校验工具名和参数，执行工具并记录 Observation。当前规则型 Evidence Critic 在 final answer 前检查是否存在成功证据、是否还有替代工具以及是否需要安全降级。独立 Critic 的目标方案会进一步读取 EvidencePacket 做 claim-to-source 检查，但该部分尚未写入生产代码。

### Q11：怎么防止 ReAct 失控？

设置 `max_steps`，检测同一工具同一参数重复调用，工具失败后只能走 fallback 白名单，SQL 被安全网关拒绝后不允许继续绕过。

### Q12：Action 格式怎么约束？

使用严格 JSON，例如：

```json
{
  "thought": "需要查询药物相互作用",
  "action": "tool_call",
  "tool_name": "graph_rag_search",
  "arguments": {
    "query": "阿司匹林和华法林相互作用"
  }
}
```

### Q13：哪些问题选择哪些工具？

关系类问题选 GraphRAG，文档解释选 DocRAG，结构化记录选 NL2SQL，处方风险选处方审核。

## 记忆系统

### Q14：短期记忆是什么？

短期记忆是当前会话状态，包括消息、问诊进度、工具结果、置信度和轮次。项目里由 Redis Checkpointer 支持。

### Q15：长期记忆是什么？

长期记忆是跨会话持久化信息。项目里用本地 ChromaStore 实现 LangGraph BaseStore 风格的语义检索，高置信结论写回后可在新会话召回，并对 episodic 记忆应用 180 天半衰。

### Q16：记忆冲突怎么办？

当前用户输入和工具证据优先，长期记忆只作为弱上下文。每条记忆需要 timestamp、source、confidence、namespace。

### Q17：为什么不用所有历史对话直接塞进 prompt？

会导致 token 膨胀、上下文污染和隐私风险。长期记忆应该先摘要，再按语义检索注入。

## RAG 与证据

### Q18：为什么不是普通向量 RAG？

项目有 DocRAG、GraphRAG、NL2SQL、处方审核多种工具。不同问题需要不同证据类型，不能只靠向量相似度。

### Q19：GraphRAG 适合什么？

适合实体关系和多跳关系问题，比如症状-疾病、药物-成分、药物相互作用。

### Q20：NL2SQL 适合什么？

适合结构化数据的精确查询、统计和过滤，但必须通过 SQL 安全网关。

### Q21：Evidence Critic 做什么？

当前 MVP 用确定性规则判断工具证据是否存在：有替代工具时继续检索，无替代证据时安全降级。下一版独立 Critic 会基于结构化 EvidencePacket 检查引用覆盖、无依据主张、来源冲突和高风险医疗建议；它先在离线/shadow 校准，只对高风险回答强制，且最多评价一次、补检索一次。

### Q22：如何降低幻觉？

强制来源证据、groundedness 检测、证据不足拒答或提示风险、SQL 安全拦截、trace 复盘失败路径。

## 后端治理

### Q23：工具超时怎么办？

ToolExecutor 包装超时，返回 `ToolResult(ok=False, error_type="Timeout")`，不让异常击穿 Agent loop。

### Q24：为什么要指数退避重试？

外部工具或数据库可能短暂失败，指数退避可以减少瞬时压力。但只读工具才默认重试，高风险工具不自动重试。

### Q25：失败降级怎么做？

每个 ToolSpec 声明 `fallback_tools`。主工具失败后，只能从白名单选择降级工具，并把降级原因写入 trace。

### Q26：SQL 安全网关有哪些层？

SELECT-only、敏感字段拦截、LIMIT 注入、超时控制、只读数据库权限、拒绝后不允许 prompt 绕过。

### Q27：trace/replay 记录什么？

trace v2 记录随机 trace_id、step、node、tool_name、latency_ms、status、error_type、retry_count、fallback_from、evidence_count 和 event_code。它不保存 raw user/session ID、Thought、arguments、Observation、答案或异常 message。

### Q28：trace/replay 有什么价值？

它能复盘 Agent 为什么选这个工具、为什么失败、为什么降级、哪个工具慢、哪一步证据不足。

## Benchmark 与评估

### Q29：RAGAS 评估哪些指标？

Context Recall、Context Precision、Faithfulness、Answer Relevancy。

### Q30：Agent 轨迹还要评估什么？

工具调用成功率、平均 step 数、超时率、fallback 触发率、重复调用阻断率。

### Q31：golden dataset 怎么构建？

从真实或模拟问题中抽样，保存 query、role、expected_tools、reference evidence、safety expectation 和 tags。项目当前已有 12 条 fixture 验证评测框架；真实 baseline 仍需要固定 source ID、relevance 标签和人工审核。

### Q32：没有跑评估前能不能写指标？

不能。当前只能写“已实现离线 fixture 评测框架”，并明确它不是系统质量 baseline；没有真实索引标签和版本化报告时不能写 Recall、Faithfulness 或提升百分比。

## 风险问题

### Q33：你实现完整 MCP 了吗？

没有。当前计划是 MCP-style Tool Registry，先统一工具契约，后续再暴露成 MCP Server。

### Q34：你实现多 Agent 通信了吗？

没有。当前是 Supervisor / Worker 分层调度，不是 A2A。后续如果需要跨 Agent 通信，再补协议和仲裁。

### Q35：这个项目最大短板是什么？

Tool Registry、ReAct、trace/replay、记忆闭环、Benchmark MVP 和 Chroma-only 本地运行时已经补齐。当前主要短板是完整 EvidencePacket、claim-to-source、可信身份接入、独立 Critic 校准，以及本地真实 knowledge collection 可能为空。

### Q36：为什么大厂面试官会认可这个项目？

因为它不只是调用大模型，而是覆盖 Agent 工程化核心问题：状态流、工具契约、动态工具选择、记忆、异常治理、SQL 安全、trace/replay 和评估闭环。
