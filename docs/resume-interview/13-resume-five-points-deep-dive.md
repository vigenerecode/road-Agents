# 简历五点逐条拷打手册

> 所有回答以 [`../CURRENT_STATUS.md`](../CURRENT_STATUS.md) 为事实基线。每条先给 30 秒回答，再给追问链、代码证据和不能越过的边界。

## 第 1 条：Redis 活跃问诊路由与 StateGraph

### 30 秒回答

```text
问诊任务一旦开始，后续用户回复通常只是症状补充，不应该每轮重新交给 Supervisor 做意图识别。我用 Redis 活跃问诊标记把同一会话直接路由到问诊子图，再由 LangGraph 的 9 个业务节点加 dispatcher、3 个动态入口恢复到正确阶段。这样把高风险问诊流程放在确定性状态机中，减少路由漂移和上下文断裂。
```

### 连环追问

1. Redis key 如何组成，TTL 如何设计？
2. Redis 标记丢失会怎样？
3. 用户中途切换任务如何退出问诊？
4. 为什么是 9 个业务节点，不是 10 个节点？
5. 三个动态入口分别承担什么恢复场景？
6. StateGraph 与 Checkpointer 的边界是什么？
7. 结论落库失败如何处理？
8. 重放同一个请求是否会重复写入？
9. 急症识别为什么必须前置？
10. 为什么不让一个 Agent 自己决定所有步骤？

### 推荐展开

```text
我的核心取舍是“确定性优先”。Supervisor 只负责新任务路由，进入问诊后由 Redis 标记维持任务归属。State 中保存的是结构化问诊事实和阶段，而不是只依赖 messages。条件边根据当前状态决定继续追问、解析上一轮回答、抽取新症状或输出结论。医疗场景里，这种可测试、可恢复的状态流比自由 Agent 更合适。
```

### 代码与测试证据

- `src/api/routers/chat.py`
- `src/agents/inquiry/graph.py`
- `test/test_memory_loop.py`

### 不能夸大

- 不能说“所有路由错误都被消除”。
- 不能把客户端传入的 user_id 说成安全认证身份。
- 不能说系统完成临床验证。

## 第 2 条：Knowledge Tool Registry

### 30 秒回答

```text
我在 Knowledge 路径把 DocRAG、GraphRAG、NL2SQL、多通道检索和处方审核注册为 5 类结构化工具。每个工具都有 JSON Schema、角色可见性、权限、超时、重试、fallback 和统一 ToolResult。LLM 只能选择注册且对当前角色可见的工具，执行层负责参数校验和异常隔离。
```

### 连环追问

1. 为什么不是直接用 Python 函数字典？
2. input_schema 和 Pydantic 校验有什么区别？
3. allowed_roles 在哪里过滤？
4. patient 为什么看不到 NL2SQL 和处方审核？
5. read/write/high_risk 如何定义？
6. 哪些错误可重试？
7. fallback 为什么必须白名单？
8. ToolResult 为什么要有 evidence_count？
9. ok=true 但 evidence_count=0 应该怎么办？
10. 如何演进成真正 MCP Server？
11. 如何支持工具版本化？
12. 如果工具数增长到 100 个，如何选择候选工具？

### 推荐展开

```text
Tool Registry 的价值不是“多包一层”，而是把工具能力变成强契约。模型只负责选择工具和生成参数；服务端负责 schema、权限、超时和错误分类。对医疗场景还要把“调用成功”和“存在有效证据”分开，所以 ToolResult 使用显式 evidence_count，未知或空证据一律 fail-closed。
```

### MCP/Skills 追问回答

```text
当前实现不是 MCP Server，所以我写 MCP-style Tool Registry。Function Calling 是模型生成结构化调用的机制；MCP 解决工具和资源的标准化接入；Skills 是指令、脚本和参考资料的可复用能力包。下一步如果做 MCP，会把 ToolSpec 映射为 tools/list 和 tools/call，并补认证、传输、生命周期和审计。
```

### 代码与测试证据

- `src/agents/knowledge/tool_specs.py`
- `src/agents/knowledge/tool_registry.py`
- `src/agents/knowledge/tool_executor.py`
- `test/test_tool_registry.py`
- `test/test_tool_role_filter.py`

### 不能夸大

- 不是完整 MCP Server。
- Registry 当前重点在 Knowledge 路径，不是所有 Worker 共用。
- report/operation Worker 仍不能说已完成工具治理。

## 第 3 条：Knowledge ReAct Tool Runner

### 30 秒回答

```text
我把自研 ReAct Runner 接入 Supervisor 实际调用的 Knowledge Worker。模型输出结构化 action，Runner 校验工具名和参数，再通过 Registry 执行并把结果作为 Observation 回填。循环由 max_steps、同工具同参数重复检测、未注册工具拒绝、SQL 安全拒绝和空证据 Gate 控制；步数耗尽时直接安全终止，不再让模型无门禁总结。
```

### 连环追问

1. 为什么手写 Runner，不直接用框架 Agent？
2. Action JSON 长什么样？
3. Markdown 代码块如何解析？
4. 非法 JSON 如何处理？
5. Observation 用什么消息角色回填？
6. 为什么重复检测使用工具名 + 排序后的参数 JSON？
7. `max_steps=4` 有什么依据？
8. 达到步数上限为什么不能强制总结？
9. 工具失败和空证据有什么区别？
10. 规则 Critic 在 final_answer 前做什么？
11. framework 模式现在是什么状态？
12. ReAct 如何做真实模型评测？

### 推荐展开

```text
我手写 Runner 是为了显式控制安全边界，而不是为了重复造框架。医疗知识回答不能只看工具是否返回字符串；必须确认是否有显式证据。Runner 记录成功证据数、失败工具数和空结果数，final_answer 前由规则 Evidence Critic 决定放行、继续检索或安全降级。P0.5 后 framework 兼容模式必须 fail-closed，不能绕过这套 Gate。
```

### 代码与测试证据

- `src/agents/knowledge/react_runner.py`
- `src/agents/workers/knowledge_agent.py`
- `test/test_react_runner.py`
- `test/test_knowledge_routing.py`
- `test/test_evidence_critic.py`

### 不能夸大

- ReAct 仅用于 Knowledge Worker。
- 独立 Critic Agent 仍是设计，尚未接在线链路。
- 不能说完成真实 LLM 生产压测。

## 第 4 条：Redis + ChromaStore 跨会话记忆

### 30 秒回答

```text
短期状态由 Redis Checkpointer 负责，长期记忆由 ChromaStore 按用户 namespace 存储。只有高置信且不是达到轮次上限被迫结束的结论才写回；新会话按语义相似度召回，并在置信度计算中最多加 0.10。episodic 问诊记录按配置的 180 天半衰期衰减，semantic 事实不衰减。
```

### 连环追问

1. 为什么要区分短期状态和长期记忆？
2. 写回守卫具体是什么？
3. 为什么强制结束的结论不能写入记忆？
4. user namespace 如何设计？
5. 客户端 user_id 有什么安全风险？
6. 召回 score 阈值如何校准？
7. 为什么最多只加 0.10？
8. episodic 和 semantic 为什么采用不同衰减？
9. 180 天半衰期如何验证？
10. 当前输入和旧记忆冲突怎么办？
11. 如何删除错误记忆？
12. 如何防止记忆污染和重复？

### 推荐展开

```text
长期记忆不是事实数据库，也不能直接覆盖当前证据。它只作为弱加权上下文：当前症状、明确否认和数据库事实优先。日期衰减解决的是陈旧 episodic 记录长期影响诊断的问题，但 0.60 阈值和 180 天半衰期目前仍是工程默认值，需要后续 Benchmark 校准，不能声称已带来某个准确率提升。
```

### 代码与测试证据

- `src/agents/inquiry/graph.py`
- `src/agents/inquiry/confidence.py`
- `test/test_memory_loop.py`

### 不能夸大

- 当前 user_id 不构成认证授权。
- 不写记忆提升诊断准确率百分比。
- 当前向量后端是 Chroma，不是 Milvus。

## 第 5 条：Agent 后端治理与安全基线

### 30 秒回答

```text
我把 Agent 工具调用当成不可信后端链路治理：ToolExecutor 负责超时、有限重试、白名单 fallback 和异常隔离；NL2SQL 有 SELECT-only、LIMIT、超时和 PII 拦截；空证据、Judge 异常、工具全失败和 max-step 都 fail-closed。trace v2 只记录工具枚举、节点、耗时、状态、错误类型、重试、fallback 和 evidence_count，不保存患者原文、Thought、参数、Observation 或答案。
```

### 连环追问

1. 错误如何分类？
2. 哪些错误可以指数退避重试？
3. 为什么高风险工具不自动重试？
4. fallback 如何避免语义不等价？
5. 一个工具失败是否影响整个任务？
6. hallucination checker 异常为什么 fail-closed？
7. 空库和空命中如何区分？
8. `/health` 和 `/health/deps` 为什么分开？
9. trace 脱敏后还能排查什么？
10. 为什么不保存 Thought？
11. REST 和 SSE 的错误协议如何统一？
12. SSE 错误事件为什么 HTTP 仍可能是 200？
13. PII 拦截具体防什么？
14. 线上发现历史 trace 含明文怎么办？
15. 如何设计熔断、限流和总调用预算？

### 推荐展开

```text
AI 后端不能只处理 HTTP 500，还要处理“成功但无证据”“JSON 非法”“模型选了不存在的工具”“Judge 自身失败”等语义错误。我的做法是把这些错误转成稳定 event_code 和 ToolResult，再由确定性 Gate 决定继续、降级或拒答。trace 只保留排障所需的元数据，隐私内容不落盘。
```

### 代码与测试证据

- `src/agents/knowledge/tool_executor.py`
- `src/agents/knowledge/nl2sql.py`
- `src/agents/knowledge/hallucination_check.py`
- `src/agents/knowledge/trace_types.py`
- `src/infra/agent_trace.py`
- `src/core/error_response.py`
- `test/test_agent_trace.py`
- `test/test_api_error_safety.py`
- `test/test_hallucination_check.py`
- `test/test_log_redaction.py`

### 不能夸大

- 不能说 trace 保存完整思维链和业务参数；当前明确不保存。
- 不能说已实现生产级熔断器和模型网关。
- 不能说真实线上流量已经验证。

## 五点串联回答

```text
这五点其实是一条完整链路：Redis 和 StateGraph 先保证任务不会在多轮中跑偏；Tool Registry 把外部能力收敛成受权限和超时控制的契约；Knowledge ReAct Runner 只在不确定的知识任务里动态选工具；Redis 和 ChromaStore 管理当前状态与跨会话记忆；最后由 fail-closed Gate、SQL 安全、trace/replay 和稳定错误协议兜住工具失败、空证据和隐私风险。
```
