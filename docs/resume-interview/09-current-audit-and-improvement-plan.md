# 当前项目、简历与面试审计及完善计划

> **历史审计快照：** 本文保留 2026-07-10/11 的调查过程和当时判断，不再作为当前事实源。唯一当前状态与 evidence manifest 见 [`../CURRENT_STATUS.md`](../CURRENT_STATUS.md)。

> 审计日期：2026-07-10，路线更新至 2026-07-11
> 代码分支：`feat/memory-loop`
> 审计范围：当前源码、`docs/` Markdown、测试、Git 提交、AnySearch 检索结果
> 说明：仓库中没有 DOCX。本报告只评价项目经历这一段，不评价学历、实习、论文等整份简历因素。
> 2026-07-11 完成事项与最新运行状态见 [`10-completed-work-record-2026-07-11.md`](./10-completed-work-record-2026-07-11.md)。

> **P1 更新：** Memory 召回闭环已于本轮完成，commit `8ece187`；P1 完成时全量测试为 `68 passed, 3 skipped, 1 warning`。
>
> **P2 更新：** Knowledge Worker 已接入可切换 ReAct 主路径，默认 `react`，显式 `framework` 回滚；非流式和 SSE 入口均传递 patient 上下文。最新全量测试为 `80 passed, 3 skipped, 1 warning`。
>
> **P3 MVP 更新：** 已加入 12 条离线 fixture、确定性评分器和 JSON/Markdown 报告；最新全量测试为 `120 passed, 3 skipped, 1 warning`。该 fixture 不是实际系统 baseline。
>
> **P4 MVP 更新：** 规则型 Evidence Critic 已接入 ReAct final_answer 前置检查；最新全量测试为 `125 passed, 3 skipped, 1 warning`。
>
> **P4 设计更新：** 用户已确认双层 Critic：确定性 Gate 常驻，独立 Critic 先用于离线/shadow，只对高风险医疗回答在线强制；最多一次评价和一次补检索。
>
> **P5-P8 更新：** P5 Hybrid Retrieval 延期；P6 改为彻底删除 Milvus和本地依赖收敛，P7 改为本地运行加固，P8 改为药物安全单链路演示。不建设 GitHub Actions，不补前端。

## 一、先说结论

当前项目底层能力大约是 **7/10**，能支撑 Agent 后端或 AI 应用后端面试，但还没有到“拿指标就能压住追问”的程度。

真正有价值的不是“医疗”或“多 Agent”标签，而是这组工程组合：

```text
确定性 StateGraph
+ 受控 ReAct Runner
+ MCP-style Tool Registry
+ trace/replay
+ SQL、角色、超时和降级安全边界
```

当前最严重的问题不是代码跑不起来，而是简历和文档已经跑到了代码前面：

1. `RAGAS + golden dataset` 没有实现，必须从当前简历删除。
2. 长期记忆已完成高置信写回、跨会话召回和日期衰减，但阈值与半衰期尚未通过 Benchmark 校准。
3. 自研 ReAct Runner 已接入 Supervisor 实际调用的 Knowledge Worker；不能扩大成“所有聊天都直接走 ReAct”。
4. 默认向量后端已经是 Chroma，简历仍写 Milvus，必须改。
5. 当前没有前端，不能把该仓库直接包装成“AI 全栈项目”。

下一步最适合做的不是继续增加 Worker、空数据上的混合检索或漂亮前端，而是按顺序完成：

```text
P4 独立 Critic 离线/shadow
-> P6 去 Milvus与本地依赖收敛
-> P7 本地运行加固
-> P8 药物安全演示闭环
```

## 二、本轮核验结果

### 2.1 测试与提交

- 最新全量测试实跑结果：`125 passed, 3 skipped, 1 warning`。
- 3 个 skipped 是依赖真实 LLM、Redis 或 Neo4j 的集成场景。
- warning 来自 `langchain-community` 停止维护提示，不影响本次测试结果，但需要后续迁移或锁定版本。
- 当前分支：`feat/memory-loop`。
- 关键提交：
  - `92ac659 feat: Agentic 底座 P0-P3 + 安全修复`
  - `6c413e0 feat(memory): InquiryDeps 注入 ChromaStore`
  - `09386cb feat(memory): node_save_record 高置信度结论写回长期记忆`
  - `8ece187 feat(memory): complete recall loop with temporal decay`
  - `742ca56 feat(knowledge): route supervisor worker through ReAct mode`
  - `515a63d feat(eval): add benchmark MVP dataset and CLI`
  - `cc47f54 feat(knowledge): add rule-based evidence critic`

### 2.2 当前能力矩阵

| 能力 | 当前状态 | 代码证据 | 简历能否写 |
| --- | --- | --- | --- |
| Redis 活跃问诊路由 | 已实现 | [`chat.py`](../../src/api/routers/chat.py) | 可以 |
| LangGraph 问诊状态机 | 已实现，9 个业务节点 + 1 个 dispatcher | [`graph.py`](../../src/agents/inquiry/graph.py) | 可以，节点数要写准 |
| 3 个动态入口 | dispatcher 可进入 `load_context`、`parse_answer`、`extract_symptoms` | [`graph.py`](../../src/agents/inquiry/graph.py) | 可以 |
| Tool Registry | 5 个知识工具已结构化注册 | [`tool_registry_factory.py`](../../src/agents/knowledge/tool_registry_factory.py) | 可以，限定 Knowledge 路径 |
| 工具治理 | schema、角色过滤、超时、重试、fallback、结构化错误已实现 | [`tool_specs.py`](../../src/agents/knowledge/tool_specs.py) | 可以 |
| 自研 ReAct Runner | 已接入 Knowledge Worker 主路径，默认 react，可显式回滚 framework | [`knowledge_agent.py`](../../src/agents/workers/knowledge_agent.py)、[`worker_tools.py`](../../src/agents/tools/worker_tools.py) | 可以，限定 Knowledge Worker |
| JSONL trace/replay | 已实现，记录步骤、工具、参数、耗时、错误、重试和降级 | [`agent_trace.py`](../../src/infra/agent_trace.py) | 可以 |
| NL2SQL 安全 | SELECT-only、LIMIT、超时、PII 拦截已实现 | [`nl2sql.py`](../../src/agents/knowledge/nl2sql.py) | 可以 |
| Chroma 长期记忆写回 | 高置信且非强制结束时写回 | [`graph.py`](../../src/agents/inquiry/graph.py) | 可以 |
| 长期记忆召回加权 | 已实现 score 过滤、跨会话召回、+0.10 上限与日期半衰 | [`graph.py`](../../src/agents/inquiry/graph.py)、[`confidence.py`](../../src/agents/inquiry/confidence.py) | 可以写闭环，不写效果百分比 |
| 规则型 Evidence Critic | 已接入 ReAct final_answer 前置决策，支持继续检索和安全降级 | [`evidence_critic.py`](../../src/agents/knowledge/evidence_critic.py)、[`react_runner.py`](../../src/agents/knowledge/react_runner.py) | 可以写 MVP，不能写 claim-to-source |
| 独立 Critic Agent | 设计已确认，生产代码未实现 | [`2026-07-11-independent-critic-agent-design.md`](../superpowers/specs/2026-07-11-independent-critic-agent-design.md) | 只能写设计和下一步 |
| Benchmark MVP | 12 条 fixture、确定性指标和 JSON/Markdown 报告已实现 | `src/evaluation/`、`evals/`、`scripts/run_benchmark.py` | 可以写评测框架，不能写真实系统 baseline |
| RAGAS / 真实 golden baseline | 无真实检索标签和模型质量报告 | Chroma 当前无真实 collection | 不能写实际指标 |
| BM25 / RRF | 未实现 | 源码无对应模块 | 只能写计划 |
| report/drug/operation Worker | `tools = []`，仍是提示词空壳 | [`workers/`](../../src/agents/workers) | 不能说已复用工具层 |
| 前端 | 无前端工程文件 | 无 `package.json`、TSX、Vue 或页面目录 | 不能定位 AI 全栈 |

### 2.3 两个容易被忽略的事实

第一，StateGraph 实际注册了 10 个节点。原简历的“9 节点”只有在明确表示“9 个业务节点，不含 dispatcher”时才成立。

第二，`test_memory_loop.py` 已有 21 个专项测试，覆盖写回守卫、原始 user namespace、跨会话召回、score 过滤、异常降级、旧状态迁移、损坏数据和 180 天日期半衰。

第三，`.gitignore` 第 74 行直接忽略整个 `docs` 目录。这些报告是本机项目文档，不进入 Git 符合当前“纯本地、不上传 GitHub”的决定；后续不再把远程版本化文档作为验收项。

## 三、原简历五条逐条审计

| 原条目 | 判断 | 直接原因 | 应怎么改 |
| --- | --- | --- | --- |
| 1. Redis + StateGraph 多轮问诊 | 可写 | 路由、状态恢复和图节点都存在 | 写成“9 个业务节点 + dispatcher / 3 个动态入口” |
| 2. MCP-style Tool Registry | 基本可写 | 5 个 Knowledge 工具已注册并受控 | 保留 `MCP-style`，不能说实现了 MCP Server；不要扩大到所有 Worker |
| 3. Knowledge ReAct Runner | 可写 | Supervisor 路由到 Knowledge Worker 后默认进入 ReAct，并保留 framework 回滚 | 限定为 Knowledge Worker，不扩大到所有聊天请求 |
| 4. 双层记忆闭环 | 可写 | 写回、召回、加权、隔离、衰减和异常降级均有专项测试 | 写清阈值与半衰期是待评测的工程默认值 |
| 5. Benchmark + RAGAS | 删除 | 没有数据集、脚本、报告和指标 | 换成 trace/replay、SQL 安全、异常隔离和自动化测试 |

还要同步改三处基础信息：

- `Milvus / MilvusStore` 改成 `Chroma / ChromaStore`。
- 删除技术栈中的 `RAGAS`。
- 项目仍在 2026 年 7 月开发，`2026.02 - 2026.05` 改成 `2026.02 - 至今`，或者改成真实结束时间。

## 四、当前可直接使用的真实简历版本

```text
天宫 AI · Agentic Workflow 与 Tool-Augmented RAG 后端系统             2026.02 - 至今
技术栈：Python 3.11 / FastAPI / LangGraph / Chroma / Redis / PostgreSQL / Neo4j / DeepSeek

1. 设计 Redis 活跃问诊标记与 LangGraph 多轮工作流：问诊进行中直达子图，避免 Supervisor
   重复意图识别；以 9 个业务节点 + dispatcher、3 个动态入口完成急症识别、症状标准化、
   置信度追问、结论持久化和跨轮状态恢复。

2. 在 Knowledge Agent 中构建 MCP-style Tool Registry，将 DocRAG、GraphRAG、NL2SQL、
   多通道检索和处方审核封装为 5 个结构化工具，统一 JSON Schema、角色可见性、超时、
   指数退避重试、白名单降级和结构化错误，隔离高风险工具。

3. 将自研 ReAct Tool Runner 接入 Supervisor 实际调用的 Knowledge Worker，默认走 react，
   可通过配置显式回滚 framework；按 JSON Action 执行 Thought -> Tool Call -> Observation，
   并以 max_steps、重复调用检测、未注册工具拒绝和失败 Observation 回填控制循环失控。

4. 实现 Redis 短期状态 + ChromaStore 跨会话记忆闭环：高置信结论自动写回，下一会话按
   原始 user namespace 语义召回并以 score 过滤；episodic 记忆按 180 天指数半衰，
   semantic 长期事实不衰减，降低陈旧结论对当前诊断的干扰。

5. 补齐 Agent 后端治理：以 JSONL trace/replay 记录工具、参数、耗时、错误、重试和 fallback；
   为 NL2SQL 增加 SELECT-only、LIMIT、超时与 PII 拦截，并用自动化测试覆盖工具治理、
   ReAct、向量后端、SQL 安全、记忆、Benchmark 和规则 Critic，当前全量 125 passed、3 skipped。
```

这版没有写任何虚构提升百分比，也把 ReAct 的范围限定在 Knowledge Worker。面试时可以把“为什么确定性 Workflow 和动态 Agent 并存”作为开场主线。

## 五、这段项目是否出彩

### 5.1 评分

| 维度 | 当前分数 | 判断 |
| --- | ---: | --- |
| Workflow / Agent 架构 | 8/10 | 有确定性路由和动态工具执行的明确边界 |
| 工具治理与安全 | 8/10 | 超时、重试、fallback、角色过滤、SQL PII、trace 比普通 Demo 完整 |
| RAG 检索深度 | 5/10 | 有 DocRAG/GraphRAG/融合，但没有 BM25、RRF、rerank 对照 |
| 评估与量化 | 3/10 | 没有 golden dataset 和质量指标，这是最大短板 |
| Memory 完整度 | 8/10 | 写回、召回、隔离、衰减和故障降级已完成，缺 Benchmark 校准 |
| 可复现与展示 | 5/10 | 后端可测，但 README、本地依赖、启动脚本和演示材料不足 |
| 全栈证据 | 2/10 | 当前没有前端 |

综合判断：

- 原简历文案约 **5.5/10**，因为有两条会被源码直接推翻。
- 底层项目约 **7.5/10**，工程治理和 Memory 闭环明显强于普通 LangChain Demo。
- 换成上面的真实版本后，项目描述约 **8/10**。
- 完成可复现 Benchmark 后，可到 **8-8.5/10**。

### 5.2 真正出彩的点

1. **没有把所有问题都交给 LLM。** 医疗问诊用 StateGraph 保证流程，知识问答才允许动态选工具，架构取舍合理。
2. **Agent 失控控制是代码，不是口号。** `max_steps`、重复调用、未知工具拒绝、失败 Observation、fallback 都能在测试中展示。
3. **安全边界具体。** 工具按角色过滤，处方审核不自动重试，SQL 有 PII 拦截，适合后端面试追问。
4. **trace 数据结构完整。** 不只记日志文本，而是记录可 replay 的结构化步骤。

### 5.3 同质化和穿帮风险

| 面试追问 | 当前风险 |
| --- | --- |
| “你的 ReAct 是线上主链路吗？” | Knowledge Worker 默认走 ReAct；聊天仍先经 Supervisor，其他 Worker 不走该 Runner |
| “Memory 怎么在下一次问诊生效？” | 可展示 write -> next-session recall -> score filter -> temporal decay -> +0.10 上限的专项测试 |
| “RAG 提升了多少？” | 没有评测集，不能给百分比 |
| “为什么叫 MCP-style？” | 因为借鉴工具契约和统一治理，不是 MCP 传输协议或 MCP Server |
| “多 Agent 如何协商？” | 当前没有 Agent-to-Agent 协商，不要写自主协商、投票或 A2A 落地 |
| “为什么是 AI 全栈？” | 当前没有前端证据，回答不了；应改投 Agent 后端定位 |
| “多个 Worker 如何复用 Registry？” | report/drug/operation 仍是空工具列表，只能说 Knowledge 路径已完成 |

## 六、AnySearch 补充的大厂面试题

### 6.1 来源说明

本轮在 2026-07-10 使用 AnySearch 检索。岗位页面属于官方来源；牛客页面属于候选人自述，只能用于观察近期趋势，不能叫“官方题库”。

### 6.2 字节方向

1. 你的 RAG 与传统 RAG 有什么不同，还是只做了框架拼装？
2. 如何评估当前 RAG 效果？错召、漏召和生成错误分别怎么归因？
3. ReAct 与 Plan-and-Execute 的适用边界和优缺点是什么？
4. 完整描述从文档解析、切块、Embedding、召回、rerank 到生成的链路。
5. 向量检索和关键词检索分别解决什么问题，为什么还需要 rerank？
6. 多跳问题需要多次检索时，如何控制步骤、成本和错误传播？
7. RAG 如何做用户权限隔离、知识时效和动态更新？
8. Prompt Engineering 与 Context Engineering 有什么区别？
9. Skill、Tool 和 Function Calling 的边界是什么？Skill 能替代 Tool 吗？
10. 多轮 Memory 如何设计？SSE 有什么局限？复杂任务准确率怎么评估？

### 6.3 阿里方向

1. 召回错误结果时怎么定位原因，漏召时怎么优化？
2. RAG 评估有哪些指标，检索层和生成层的指标怎么分？
3. RAGAS 的 Faithfulness 和 Answer Relevance 如何计算，LLM-as-judge 有什么偏差？
4. BM25 的数学原理是什么，相比 TF-IDF 改进了什么？
5. LangGraph 如何搭图，Checkpointer 与 Store 的 Memory 机制有什么区别？
6. HyDE 生成内容质量差时，如何衡量它对检索的影响？
7. 向量数据库如何选型？数据规模、过滤、并发、运维和成本怎么权衡？
8. Token 吞吐量、首 Token 延迟和端到端延迟分别如何测？
9. 模型循环、重复回答和长上下文遗忘分别如何处理？
10. 多工具链路延迟高时，怎样并行、缓存、剪枝和降级？

### 6.4 腾讯方向

1. 模型输出失败可以分成哪些类型，工业兜底怎么做？
2. 文本分块长度如何选择，过长和过短分别有什么代价？
3. 为什么用向量库，而不是 MySQL/PostgreSQL？什么情况下 pgvector 已经够用？
4. RAG 召回率如何评估，Relevant 文档集合怎么标注？
5. 如何检测死循环、重复 Tool Call 和重复输出？
6. 如何设计可插拔工具架构，schema、权限、版本和错误协议怎么统一？
7. MCP、A2A、Skills、Function Calling 分别解决什么问题？
8. Redis 有哪些数据结构，缓存一致性、分布式锁和过期策略怎么做？
9. 线程与协程有什么区别，FastAPI 的异步调用什么时候仍会阻塞？
10. HTTP 与 RPC、SSE 与 WebSocket 的边界是什么？

### 6.5 当前项目能回答到什么程度

| 题目类型 | 当前状态 | 需要补什么 |
| --- | --- | --- |
| Workflow vs Agent | 强 | 用问诊状态机和 Knowledge ReAct 做真实对比 |
| Tool 可插拔与失控控制 | 强 | 展示 Registry、Runner 和单测 |
| 权限、SQL、超时、降级 | 强 | 展示角色过滤和 PII 绕过测试 |
| Memory | 强 | 展示 21 项专项测试，同时承认阈值和半衰期待 Benchmark 校准 |
| RAG 效果评估 | 弱 | 建 golden dataset 和基线报告 |
| BM25、RRF、rerank | 弱 | 做对照实验，不能只背原理 |
| 延迟、成本、吞吐 | 弱 | 从 trace 聚合 P50/P95、Token 和调用成本 |
| 前端 Agent 交互 | 无 | 只在明确投 AI 全栈时补 |

## 七、详细完善计划

### P0：清理事实错误和文档冲突

**目标：** 保证简历、README 和代码说的是同一件事。

执行步骤：

1. 用本报告中的五条替换旧简历版本。
2. 删除技术栈里的 `RAGAS`，将默认后端从 Milvus 改为 Chroma。
3. 将旧路线图标记为历史计划，不再当当前完成状态。
4. README 补充真实架构、接口路径、Python 3.11 环境、Chroma 默认后端和测试命令。
5. 将日期改成真实时间，不再使用已经结束的 `2026.05`。
6. 明确 `docs/` 的版本控制策略；需要提交时收窄 `.gitignore`，不要让文档长期只留在单机。

验收标准：

- `rg -n "技术栈：.*Milvus|由 MilvusStore 实现|RAGAS.*提升" docs/resume-interview/01-resume-versions.md` 无过时已实现主张；术语替换表可以保留错误示例。
- 简历每一条都能指向源码或测试。
- 不出现“主链路已采用”“多 Agent 自主协商”“指标已提升”等超前措辞。

预计工作量：0.5 天。

### P1：完成 Memory 读取和加权闭环

**状态：已完成，commit `8ece187`。**

**结果：** 高置信问诊结论可在下一次会话中按原始 user namespace 召回；无关结果由 `MEMORY_RECALL_MIN_SCORE=0.60` 过滤，episodic 记忆按 `MEMORY_DECAY_HALF_LIFE_DAYS=180` 半衰，semantic 记忆不衰减。

执行步骤：

1. 在 `node_load_context` 读取第一轮用户问题。
2. 使用 `deps.store.asearch(("users", patient_id, "memories"), query=..., limit=5)` 召回。
3. 只提取必要的 `content/disease/confidence/timestamp`，过滤低质量或过期记录。
4. 填入 `PatientContext.long_term_memories`。
5. 让 `apply_context_weights` 的历史命中分支真实触发 `+0.10`。
6. 补齐异常降级：Chroma 不可用时返回空记忆，不阻断问诊。

必须补的测试：

- 高置信结论写回。
- 低置信结论不写回。
- `force_conclude=True` 不写回。
- patient namespace 隔离。
- 新会话能召回旧会话结论。
- 召回疾病名后置信度从 `0.50` 变为 `0.60`。
- Store 异常时主流程继续。

验收标准：测试中完成“会话 A 写回 -> 会话 B 召回 -> 候选加权”的端到端闭环。

预计工作量：1 天。

### P2：用 Feature Flag 接入 ReAct 主路径

**状态：已完成，commit `742ca56`。**

**结果：** Supervisor 保持意图路由职责；实际 `call_knowledge_agent` 从 `ToolRuntime` 读取 user/session/role，并进入统一 Knowledge 执行入口。默认模式为 `react`，`KNOWLEDGE_AGENT_MODE=framework` 可显式回滚。不做同一请求内自动双执行，避免工具副作用、成本和延迟翻倍。

执行步骤：

1. 新增 `KNOWLEDGE_AGENT_MODE=react|framework` 和 `KNOWLEDGE_REACT_MAX_STEPS=4`，配置层限制合法值。
2. 新增 `answer_knowledge_question()`，统一选择 framework 或 ReAct。
3. `call_knowledge_agent` 使用注入式 `ToolRuntime[UserContext]` 传递 `user_id/role/session_id`，runtime 不暴露给模型参数。
4. public chat 角色固定为 `patient`；framework tools 和 Registry 共用 SQL/处方角色策略。
5. 非流式 `ainvoke` 和 SSE `astream` 都传递相同上下文；SSE 仍保持现有 messages 输出协议。
6. ReAct trace 首事件写入 `runner_start` 和 `mode=react`。
7. 根路径新增 API 服务发现 JSON，避免把 `/` 的 404 误判为服务未启动。

必须补的测试：

- framework/react 两种模式路由和非法 mode 拒绝。
- patient 在 framework/Registry 两条路径都看不到 NL2SQL 和处方工具。
- Runner 超时、未知工具、重复调用和 max_steps。
- `/api/v1/chat` 经 fake Supervisor 调用实际 Worker tool，并验证默认 patient 上下文。
- SSE 将相同 patient 上下文传给 Supervisor。
- `runner_start` trace 明确记录 react 模式。
- feature flag 回滚不改变 Knowledge 回答字符串协议。

验收结果：P2 专项 `17 passed`；Memory 专项 `21 passed`；全量 `80 passed, 3 skipped, 1 warning`；`compileall` 通过。Uvicorn 在 Python 3.11.9 下启动，`/`、`/health`、`/docs` 均返回 200。Docker Desktop 未启动时外部依赖功能不可用，且 lifespan 的 MinIO 失败探测会拖慢启动约 30 秒。

预计工作量：1-2 天。

### P3：Benchmark MVP

**状态：MVP 已完成，commit `515a63d`。**

已实现：

- 12 条版本化 fixture。
- Pydantic case/observation/metadata 契约。
- 工具选择、权限违规、重复调用、规则合规、timeout/fallback 和 P50/P95 指标。
- JSON 与 Markdown 报告。
- CLI 和固定 fixture 报告。

必须保留的限制：

- fixture 验证的是评测框架，不是系统质量。
- 当前没有 `relevant_doc_ids`，检索指标为 `not_evaluated`。
- Chroma 无真实 knowledge collection，不能写 Recall、Faithfulness 或提升百分比。

后续 Benchmark 工作只服务两个目标：独立 Critic 校准和 P8 演示。P5 不再依赖空数据的 Benchmark 继续推进。

### P4：规则型 Critic MVP 与独立 Critic 设计

#### 已完成的规则 MVP

- 动作固定为 `finalize/retrieve_more/safe_fallback`。
- 有成功且非空工具结果时允许 final answer。
- 无证据但有替代工具和剩余步数时继续检索。
- 所有工具失败且无替代时返回 `insufficient_evidence`。
- 决策写入 `evidence_critic` trace。
- commit `cc47f54`；最新全量 `125 passed, 3 skipped, 1 warning`。

#### 当前局限

- 只数工具和非空结果，不检查草稿答案。
- 未调用工具的 direct final 仍放行。
- `_force_summary()` 绕过 Critic。
- 没有 claim-to-source、引用 ID 和来源冲突检查。
- 另有 `hallucination_check.py`，但它未测试、复用同模型并在异常时 fail-open。

#### 已确认的独立 Critic 方案

采用双层架构：

1. 确定性 Evidence/Safety Gate 常驻。
2. 独立 Critic 先接离线 Benchmark 和 shadow。
3. 只对用药、急症、诊断倾向等高风险回答强制。
4. Critic 只输出结构化判定，不直接改写答案或调用工具。
5. 最多评价一次，最多补检索一次。
6. 高风险 Critic 故障 fail-closed。

第一实现任务不是写复杂 prompt，而是建立 `EvidencePacket`，让 Critic 能读取稳定 source ID、原始证据、分数和来源类型。

详细设计：`docs/superpowers/specs/2026-07-11-independent-critic-agent-design.md`。
实施计划：`docs/superpowers/plans/2026-07-11-independent-critic-agent.md`。

### P5：Hybrid Retrieval

**状态：延期。**

恢复条件：

- 有合法的本地知识文档。
- 文档、页码、chunk 和 source ID 固定。
- 至少 20 条 relevance 标注。
- Dense-only baseline 可稳定重跑。

满足前不实现 BM25/RRF，也不把它写成当前下一步。

### P6：本地依赖收敛与彻底移除 Milvus

**目标：** Python 3.11 + Chroma only，在低配置机器上不再安装或启动 Milvus 体系。

执行范围：

- 删除 `pymilvus`。
- 删除 `MILVUS_HOST/MILVUS_PORT` 和多后端假象。
- 删除 `src/infra/milvus_client.py`、`src/infra/milvus_store.py`。
- 删除 compose 中 etcd、Milvus、Attu 及对应 volumes。
- 将 `milvus_doc_id` 迁移为 `vector_doc_id`，或证明无调用方后删除。
- 清理生产代码中的 Milvus 注释和日志。
- MinIO 改为 `files` profile，Neo4j 改为 `graph` profile。
- 不建设 GitHub Actions，使用本地 PowerShell 验证脚本。

验收：生产代码、依赖和 compose 无 Milvus 运行引用；Python 3.11 干净安装、`pip check`、全量测试和 `docker compose config` 通过。

### P7：本地运行加固

**目标：** minimal 模式快速启动，可选服务失败不阻塞 API，启动/验证/停止可重复。

执行范围：

- `minimal` 模式：FastAPI + Chroma，不要求 Docker。
- `standard` 模式：增加 PostgreSQL + Redis。
- Neo4j/MinIO 使用显式 profile。
- 未启用依赖不探测；启用的可选依赖单项超时不超过 2 秒。
- `/health/deps` 返回 `enabled/ok/error/latency_ms`。
- API 错误只返回稳定 code、message、trace_id，不返回 traceback。
- 增加 setup/start/stop/smoke/verify PowerShell 脚本。
- 固定 success、fallback、insufficient_evidence 三条脱敏 trace。

验收：minimal 启动不再因 MinIO/Neo4j 等待约 30 秒；smoke 完成后停止脚本能确认 8080 已释放。

### P8：药物安全演示闭环

**目标：** 不补前端，完成一条可离线复现、可回放、可评估的高风险 Agent 链路。

固定案例：

1. 有依据的药物科普，Critic finalize。
2. 无证据，safe fallback。
3. 高风险个体化用药，human review 或安全降级。
4. 来源冲突，不由模型自行挑选答案。

输出：

```text
data/demo-runs/<run_id>/summary.md
data/demo-runs/<run_id>/report.json
data/demo-runs/<run_id>/traces/
data/demo-runs/<run_id>/cases/
```

fixture 模式不依赖真实 LLM、Redis、Neo4j 或 MinIO；live 模式缺依赖时必须明确失败，不能用 fixture 冒充。

## 八、建议执行顺序

| 顺序 | 任务 | 完成后新增的真实证据 |
| ---: | --- | --- |
| 1 | P0 文档事实清理（完成） | 简历不再有明显事实错误 |
| 2 | P1 Memory 闭环（完成） | 跨会话召回、score 过滤、日期衰减 |
| 3 | P2 ReAct 主路径（完成） | Knowledge Worker 默认走受控 Runner |
| 4 | P3 Benchmark MVP（完成） | 离线评测框架和 fixture 报告 |
| 5 | P4 规则 Critic MVP（完成） | 无证据时继续检索或安全降级 |
| 6 | P4 独立 Critic | EvidencePacket、shadow、校准和高风险门禁 |
| 7 | P6 本地依赖收敛 | Chroma only、无 Milvus、Python 3.11 可复现 |
| 8 | P7 本地运行加固 | 快速启动、健康检查、本地脚本和 trace 样例 |
| 9 | P8 药物安全演示 | 四案例本地报告和完整决策链 |

P5 Hybrid Retrieval 保持延期；前端退出当前路线。

## 九、面试准备顺序

1. 先练 90 秒项目介绍，只讲 Workflow/Agent 边界和最难的工程问题。
2. 准备一张架构图，标清 API、Supervisor、InquiryGraph、Knowledge Runner、Registry 和各存储。
3. 准备三条 trace：成功、工具失败后 fallback、证据不足后安全降级。
4. 准备三个失败案例：SQL PII 绕过、Memory 曾经只写不读、hallucination checker 曾在异常时 fail-open；讲清根因、修复计划和测试口径。
5. 按第六章逐题回答，答案必须落到当前代码，不背抽象定义。
6. 当前可以展示 Benchmark fixture 框架，但仍统一说明“fixture 不是系统 baseline，无可信效果百分比”。

## 十、现在最具体的下一步

P1、P2、Benchmark MVP 和规则型 Evidence Critic MVP 已完成。当前最具体的代码下一步是 P4-A：建立 `EvidencePacket/CriticRequest/CriticDecision`，统一规则 Critic 与现有 hallucination check 的边界，并先接离线/shadow。P5 Hybrid Retrieval 明确延期；随后执行 P6 去 Milvus、P7 本地运行加固和 P8 药物安全演示。

## 十一、AnySearch 来源

### 候选人面经

- 字节 Agent 后端一面：https://www.nowcoder.com/feed/main/detail/d73020680b3b42c3ac579e2f25721d90
- 字节 Agent 后端二面：https://www.nowcoder.com/feed/main/detail/d9c10e9ec1294800990b6388a8bb9229
- 字节 AI Agent 二面：https://www.nowcoder.com/feed/main/detail/d31969d954a94f1cb1bb06abc3196fe9
- 字节 Agent 开发一面：https://www.nowcoder.com/feed/main/detail/9552c75f6cf044a4992fef897c6c7d4c
- 阿里淘天 AI Agent 二面：https://www.nowcoder.com/feed/main/detail/a8cce58f881d4304b2b994b704069724
- 阿里 Agent 研发一面：https://www.nowcoder.com/feed/main/detail/9982e3162a5e4c49b3f13bda8a53533b
- 阿里国际 Agent 面经：https://www.nowcoder.com/feed/main/detail/a1e6f0141e284dba99889d26342b33ef
- 腾讯 Agent 开发一面：https://www.nowcoder.com/feed/main/detail/352203a181fc48d5ab172b6badd8148e
- 腾讯云 AI 应用二面：https://www.nowcoder.com/discuss/866416584925929472

### 官方页面

- 字节 AI Agent 后端岗位：https://jobs.bytedance.com/experienced/position/7636694952900004101/detail
- 字节 AI 应用前端岗位：https://jobs.bytedance.com/experienced/position/7303931697568860453/detail
- 腾讯 AI 工具岗位：https://careers.tencent.com/jobdesc.html?postId=2053645695394689024
- LangGraph Persistence：https://docs.langchain.com/oss/python/langgraph/persistence

## 十二、审计边界

- 面经会受团队、岗位、候选人经历影响，不保证复现同一套问题。
- 当前最新全量测试为 `125 passed, 3 skipped, 1 warning`；没有连接真实模型和全部中间件，`3 skipped` 的集成风险仍存在。
- 本轮只落地设计和路线 Markdown，没有实现独立 Critic 或 P6-P8 生产代码；后续每完成一个阶段，应同时更新实施日志、测试数和简历版本。
