# 调研发现

> 本文件按执行时间保留调查过程。前半部分的“未完成”结论是 P1/P2 开始前的历史快照；当前事实以文末 `P1 Memory 实施结果` 和 `P2 Knowledge ReAct 主路径实施结果` 为准。

## 可信来源范围

- 本地源码与测试：事实依据。
- `docs/`：作者主张、计划和历史审计，需要源码复核。
- AnySearch 网页结果：面试趋势参考，不作为本地实现证据。

## 已知背景

- 项目已从默认 Milvus 切换为 Chroma 本地持久化，Python 基线改为 3.11。
- 2026-07-10 新增 memory-loop 设计、计划和进度文档，需要核对实现状态。

## 第一批文档发现

- `08-implementation-log.md` 声称 P0-P3 已落地：Tool Registry、JSONL Trace/Replay、自研 Knowledge ReAct Runner，测试为 `47 passed, 3 skipped`。
- 实施日志还声称 code review 后补了 NL2SQL PII 绕过修复、基于 role 的工具注册过滤、ReAct 顶层异常兜底。
- `04-risk-map-and-roadmap.md` 仍把 Tool Registry、ReAct、Trace 写成“审核后再写”，已明显过时。
- `resume-audit-and-plan.md` 是 2026-07-05 的旧基线，其中 P0 硬伤、Milvus 默认后端、长期记忆 TODO 等结论可能已失效，必须逐条复核。
- 当前最可能形成差异化的不是医疗场景本身，而是“确定性 StateGraph + 受控 ReAct + Tool Registry + trace/replay + 安全治理”的混合架构。
- 当前最大简历短板仍可能是没有 golden dataset、没有评估指标、没有混合检索实验；这些不能被 P1-P3 的代码量掩盖。

## 源码与测试核验

- 全量测试实跑：`49 passed, 3 skipped, 1 warning`，高于实施日志记录的 47 个通过项；warning 是 `langchain-community` 逐步停止维护。
- P1 Tool Registry 真实存在，包含 schema、permission、timeout、retry、fallback、结构化错误；角色过滤也有测试。
- P2 Trace/Replay 真实存在，使用 JSONL 本地落盘，可记录工具、参数、耗时、错误、重试和 fallback。
- P3 自研 ReAct Runner 真实存在，具备 max_steps、重复调用检测、未知工具拒绝、失败 observation 回填和顶层异常兜底。
- 但 `/api/v1/chat` 仍走 Supervisor `create_agent` 路径；`run_knowledge_react()` 只是可切换旁路入口，当前生产路由没有接入。简历应写“实现并提供可切换路径”，不能写“主链路全面采用自研 Runner”。
- memory-loop 当前完成：InquiryDeps 注入 store、高置信且非 force-conclude 的结论写回 Chroma、低置信/强制结束跳过。
- 审计当时 memory-loop 未完成：`node_load_context` 仍保留 `TODO 从Milvus加载长期记忆`；该问题已在 P1 修复。
- `test/test_memory_loop.py` 当前只有 2 个测试：依赖容器持有 Store、高置信结论写回；没有召回、召回后加权、低置信跳过、强制结束跳过测试。代码虽然有跳过分支，仍缺回归保护。
- 当前分支为 `feat/memory-loop`；已有提交 `92ac659`（P0-P3）、`6c413e0`（store 注入）、`09386cb`（高置信写回）。
- 代码中没有 Evidence Critic、golden dataset/RAGAS 脚本、BM25/RRF 混合检索实现。
- 简历版本仍写 `Milvus` / `MilvusStore` / `RAGAS`，与当前默认 Chroma 和未实现评估不一致，需要立即改。
- 当前没有 `package.json`、前端框架配置或页面源码，项目是后端 API，不应直接定位成“AI 全栈项目”。
- `report_agent.py`、`drug_agent.py`、`operation_agent.py` 都以 `tools = []` 创建 Agent，仍是提示词空壳；“不同 Worker 已复用统一工具层”需要降级。
- `README.md` 仍保留大量 Milvus 旧描述，架构、启动依赖、接口路径、测试命令和当前 Chroma 默认后端都没有讲清楚。
- `requirements.txt` 默认路径虽然已经使用 Chroma，但仍保留 `pymilvus`，而且是完整环境冻结清单；后续应拆核心依赖与可选 Milvus 依赖。
- `docs/resume-interview/01/03/05/06/07` 仍混有 Milvus、完整 Memory 闭环、Evidence Critic 或 RAGAS 的未实现话术；`08-implementation-log.md` 的测试数仍是 `47 passed`。当前文档不能直接当简历答案背诵。
- `.gitignore:74` 以 `docs` 忽略整个文档目录；本轮文档存在于磁盘但默认不进入 Git。该规则来自既有配置，本轮未擅自放开全部历史文档。

## AnySearch 第一批面试调研

外部搜索结果只作为趋势参考，可靠性排序为：真实面经页面 > 多来源汇总 > 培训/营销文章。

### 高频问题

- 字节方向：手写 ReAct 消息流；tool observation 应放什么角色；如何做 max iteration、重复 tool call 检测、失败换路；多路检索是否有权重和评估；Recall@K 的测法、数据集更新与防过拟合。
- 腾讯方向：Workflow / Agent / Tool 边界；MCP / A2A / Skills / Function Calling 区别；模型输出失败分类与工业兜底；RAG 分块、索引、召回率；可插拔工具架构；Memory 与上下文压缩。
- 阿里方向：异构文档解析和信息损失；如何判断回答错误；LLM-as-judge 的正确率与自一致性；检索召回率和忠实度的分子分母；Agent 架构分层与落地瓶颈；LoRA 是否真实落地。
- 通用后端追问：Redis 数据结构、协程/线程、HTTP/RPC、数据库安全、超时重试、可观测性、成本和延迟预算。

### 与当前项目的直接映射

- 已有强匹配：ReAct loop 控制、Tool Registry、角色权限、SQL PII 拦截、trace/replay、Workflow vs Agent、双层 Memory 设计。
- 审计当时部分匹配：长期记忆只完成写回；该问题已在 P1 修复。上下文摘要和 RAG 多路融合仍缺定量实验。
- 明显空缺：Recall@K、Context Recall/Precision、Faithfulness、Answer Relevancy、评测集更新机制、LLM-as-judge 偏差控制、BM25/RRF、成本与延迟统计。

### 已确认来源

- 发现AI三厂横评：https://www.faxai.cn/archives/6508 （二手汇总，适合看厂别差异，不适合当唯一证据）
- 2026 大厂题目汇总：https://gitcode.csdn.net/6a236d7b662f9a54cb7a2bf1.html （多渠道汇总，包含牛客转述）
- 腾讯 Agent 开发一面：https://www.nowcoder.com/feed/main/detail/352203a181fc48d5ab172b6badd8148e （真实面经，问题集中在失败兜底、RAG 指标、MCP/Skills）
- 腾讯云 AI 应用二面：https://www.nowcoder.com/discuss/866416584925929472 （真实面经，显示 AI 岗仍会深挖后端基础）

### 2026-07-10 AnySearch 定向复核

本轮使用 AnySearch `batch_search` 对牛客原始页面做定向检索。页面属于候选人自述，不代表公司官方题库，但比培训机构汇总更适合判断近期追问方向。

- 字节 Agent 后端二面：https://www.nowcoder.com/feed/main/detail/d9c10e9ec1294800990b6388a8bb9229
  - ReAct 与 Plan-and-Execute 的取舍。
  - 从切块到生成的完整 RAG 流程。
  - 向量/关键词多路检索、rerank、多跳 RAG。
  - 知识权限隔离、时效性、RAG 与微调边界。
- 字节 Agent 后端一面：https://www.nowcoder.com/feed/main/detail/3103c23ef1b4419e89e4b16f1867be47
  - 幻觉与生成质量、rerank、多 Agent 上下文隔离。
  - PostgreSQL/MySQL、Redis 锁、缓存一致性、击穿/穿透/雪崩。
- 字节 Agent 开发一面：https://www.nowcoder.com/feed/main/detail/9552c75f6cf044a4992fef897c6c7d4c
  - 多维查询改写、召回流程、上下文工程、Skills 原理。
  - Python GIL、线程锁、Self-Attention 等基础原理。
- 阿里淘天 AI Agent 二面：https://www.nowcoder.com/feed/main/detail/a8cce58f881d4304b2b994b704069724
  - RAG 错召与漏召如何优化、如何评估 RAG、LoRA 低秩原理、DPO 输出变长、SFT 灾难性遗忘。
- 腾讯 Agent 开发一面：https://www.nowcoder.com/feed/main/detail/352203a181fc48d5ab172b6badd8148e
  - 模型失败兜底、RAG 指标、工具架构、MCP/Skills 等 Agent 工程问题。
- 腾讯云 AI 应用二面：https://www.nowcoder.com/discuss/866416584925929472
  - RAG 检索、向量库、中间件、MCP 与 Skills。
  - 线程/协程、HTTP/RPC、Redis、Linux I/O、KV Cache 等基础能力。
- 字节 Agent 后端一面：https://www.nowcoder.com/feed/main/detail/d73020680b3b42c3ac579e2f25721d90
  - 项目与传统 RAG 的差异、效果评估与失败归因、Embedding 策略。
  - Context Engineering 与 Prompt Engineering、Skill 与 Tool/Function Call 的边界。
- 字节 AI Agent 二面：https://www.nowcoder.com/feed/main/detail/d31969d954a94f1cb1bb06abc3196fe9
  - Memory、多 Agent 策略切换、SSE 局限、RAG 动态更新、复杂任务准确率评估。
- 阿里 Agent 研发一面：https://www.nowcoder.com/feed/main/detail/9982e3162a5e4c49b3f13bda8a53533b
  - HyDE 质量衡量、LoRA 参数、Token 吞吐量、向量库选型。
- 阿里国际 Agent 面经：https://www.nowcoder.com/feed/main/detail/a1e6f0141e284dba99889d26342b33ef
  - BM25 数学原理、LangGraph Memory、长上下文遗忘、MinerU、RAGAS 指标计算。

### P1/P2 执行前能力矩阵（历史快照）

| 能力 | 状态 | 直接证据 | 简历处理 |
| --- | --- | --- | --- |
| Redis 活跃问诊路由 | 已实现 | `src/api/routers/chat.py` | 可写 |
| StateGraph 问诊流 | 已实现，10 个注册节点 | `src/agents/inquiry/graph.py` | 写清“9 个业务节点 + 1 个 dispatcher” |
| MCP-style Tool Registry | 已实现于 Knowledge 路径 | `tool_registry*.py`、`test_tool_registry.py` | 可写，但不能说 MCP Server |
| 自研 ReAct Runner | 已实现旁路，未接聊天主链路 | `react_runner.py`、`knowledge_agent.py` | 降级为“提供可切换执行路径” |
| trace/replay | 已实现 JSONL 追踪 | `agent_trace.py`、`test_agent_trace.py` | 可写 |
| SQL 安全网关 | 已实现核心拦截 | `nl2sql.py`、`test_nl2sql_security.py` | 可写 |
| 双层长期记忆闭环 | 只完成高置信写回 | `node_save_record` 已写，`node_load_context` 仍 TODO | 不能写完整闭环 |
| RAGAS/golden dataset | 未实现 | 源码、测试、脚本均无实现 | 删除 |
| BM25/RRF/Evidence Critic | 未实现 | 源码、测试、脚本均无实现 | 只能列计划 |
| 多 Worker 工具复用 | 只在 Knowledge 路径较完整 | report/drug/operation 的 `tools=[]` | 降级 |
| 前端 | 不存在 | 无前端工程文件 | 不投“AI 全栈”叙事 |

### 官方岗位要求交叉验证

- 字节官方 AI Agent 后端岗位：https://jobs.bytedance.com/experienced/position/7636694952900004101/detail
- 字节官方 AI 应用前端岗位：https://jobs.bytedance.com/experienced/position/7303931697568860453/detail
  - 官方页面明确要求 React/Vue/Angular、JavaScript/TypeScript、前端工程化、API 对接、自动化测试和 AI Agent 交互集成。
  - 当前仓库没有对应代码，因此“AI 全栈”不能靠 FastAPI + Agent 后端替代。
- 腾讯官方 AI 工具岗位：https://careers.tencent.com/jobdesc.html?postId=2053645695394689024
- LangGraph 官方 Persistence：https://docs.langchain.com/oss/python/langgraph/persistence
  - 官方定义与本项目目标一致：Checkpointer 负责 thread-scoped 短期状态，Store 负责 cross-thread 长期记忆。
  - 本项目已经有两类存储基础，但 Store 的读取未接入问诊节点，所以仍不能称为闭环。

## 最终决策

- 当前真实简历五条已写入 `docs/resume-interview/01-resume-versions.md` 和最终审计报告。
- 项目底层约 7/10，修改事实错误后的项目描述约 7.5/10。
- 核心亮点：确定性 StateGraph + 受控 ReAct + Tool Registry + trace/replay + SQL/角色安全。
- 审计时核心穿帮点：旁路 ReAct、只写不读的 Memory、没有 Benchmark、空壳 Worker、没有前端；其中前两项已在 P1/P2 修复。
- 当前执行顺序：P1 Memory（完成）-> P2 ReAct 主路径（完成）-> P3 Benchmark -> P4 Critic -> P5 Hybrid Retrieval -> P6 工程化 -> 可选前端。

## P1 Memory 实施结果

- commit：`8ece187 feat(memory): complete recall loop with temporal decay`。
- 高置信且非强制结束的问诊结论写入 Chroma；低置信、强制结束、匿名和 Store 异常都有测试。
- 下一会话按原始字符串 user namespace 召回，最低 cosine score 默认 `0.60`，结果与已有记忆去重合并。
- `episodic` 问诊记忆按 180 天指数半衰；`semantic` 过敏史/长期事实不衰减。
- 同疾病多条记忆只取最大有效 bonus；新记忆 `0.50 -> 0.60`，180 天记忆 `0.50 -> 0.55`。
- 旧 Redis 数字 patient_id 和旧字符串记忆可反序列化。
- 验证：Memory `21 passed`；全量 `68 passed, 3 skipped, 1 warning`。

## P2 Knowledge ReAct 主路径实施结果

- 旧结论“ReAct 只是旁路”已经失效。Supervisor 仍负责意图路由，但其实际 `call_knowledge_agent` Worker 现在默认调用自研 ReAct Runner。
- `KNOWLEDGE_AGENT_MODE=react|framework` 提供显式切换；默认 react，不做同请求自动双执行 fallback。
- `ToolRuntime[UserContext]` 传递 user/session/role，模型可见参数仍只有 message。
- public chat 固定默认 patient；framework 和 Registry 共用 SQL/处方角色策略，避免回滚后越权。
- 非流式 chat 与 SSE 均向 Supervisor 传入 patient context。SSE 漏传问题由失败测试复现后修复。
- ReAct trace 首事件记录 `runner_start / mode=react`。
- 根路径 `/` 已增加服务发现 JSON；无前端这一事实不变。
- 验证：P2 专项 `17 passed`；Memory `21 passed`；全量 `80 passed, 3 skipped, 1 warning`；Python 3.11.9 Uvicorn 烟测通过。
- Docker Desktop 未启动，因此本轮只证明 API 进程、路由和离线契约可用，不能声称真实 Redis/Neo4j/LLM 集成已验证。
- 下一优先级改为 P3 Benchmark。没有 golden dataset 前，Memory 的 180 天半衰和 `0.60` 召回阈值都只能叫工程默认值。

## 2026-07-11 文档复核

- 最新全量复跑：`80 passed, 3 skipped, 1 warning in 10.27s`；`compileall` 和 `git diff --check` 通过。
- 当前 `8080` 未监听，不能继续写“服务正在运行”；历史烟测 200 结果仍有效，但需要重新启动才能访问。
- 独立 reviewer 因外部模型连接断开失败，没有形成可引用的审查结论。
- 新增 `docs/resume-interview/10-completed-work-record-2026-07-11.md`，作为当前完成事项入口。

## P3 Benchmark 设计发现

- 当前仓库没有 eval/benchmark/golden/RAGAS 实现，只有 `src/agents/knowledge/trace_types.py` 等运行轨迹结构。
- 现有 `ReActResult` 已提供 answer、steps、stop_reason、trace_id、tool_calls，可直接支持 Agent 层基础指标。
- `ToolResult` 已提供 ok、latency_ms、retry_count、fallback_from 和错误类型，可支持成功率、超时率、fallback 率与延迟统计。
- `data/raw/medical.json` 约 47 MB，是原始知识数据，不是人工标注评测集；PowerShell 全量 `ConvertFrom-Json` 在 30 秒内超时。
- 当前依赖已有 numpy/pandas，但没有 RAGAS/evaluate/datasets。第一版应优先用 Python 标准库实现确定性指标，避免先引入重依赖和模型 judge。
- P3 需要先明确运行边界：纯离线结果评分、真实检索评测，或真实 LLM 端到端评测。三者的复现性、基础设施要求和成本不同。
- `medical.json` 不是单个 JSON 数组，而是 JSONL；直接 `json.loads()` 会报 `Extra data: line 2`。
- 本机 `data/chroma` 当前 collection 列表为空，现阶段直接跑真实文档 Recall@K 只能得到空库结果。
- `AgentTraceEvent` 已记录 tool_name、status、latency_ms、retry_count、fallback_from，足以先做工具选择、成功率、超时、fallback 与延迟指标。
- `search_docs_raw()` 的 hit 包含 `id` 和 score，未来检索评测可以按 relevant_doc_ids 计算 Recall@K/MRR；但当前缺知识文档索引和标注 ID。

## P3 Benchmark MVP 实施结果

- 已实现 Pydantic 契约、确定性指标、JSONL runner、JSON/Markdown 报告和 CLI。
- 12 条 fixture 覆盖 doc/graph/multi/SQL/处方/fallback；刻意保留 mismatch、越权、timeout 和 fallback。
- fixture 报告明确标记 `FIXTURE ONLY - NOT A SYSTEM BASELINE`。
- 当前无 relevant_doc_ids，因此 retrieval 状态为 `not_evaluated`，没有伪造 Recall 分数。
- Benchmark 专项 `40 passed`；全量 `120 passed, 3 skipped, 1 warning`。
- commits：`dcfe330`、`ad53e7e`、`baac7e4`、`515a63d`。
- 下一步直接做最小规则型 Evidence Critic；真实模型 baseline 后续再补。

## P4 Evidence Critic MVP 实施结果

- 新增纯规则 `review_evidence()`，动作固定为 finalize/retrieve_more/safe_fallback。
- ReAct 已有成功且非空工具证据时允许 final_answer。
- 已调用工具但没有证据、仍有未尝试工具且有剩余步数时继续检索。
- 所有已尝试工具失败且无替代工具时返回 `insufficient_evidence` 安全回答。
- 每次决策写入 `evidence_critic` trace，不增加第二次 LLM 调用。
- 为兼容现有框架，未调用任何工具的直接 final_answer 暂时放行；max_steps force_summary 也尚未经过 Critic。
- P4 相关 `14 passed`；全量 `125 passed, 3 skipped, 1 warning`。
- commit：`cc47f54 feat(knowledge): add rule-based evidence critic`。
- P5 不能直接开做真实对照：当前 Chroma 没有 collection，需要先准备可追溯索引语料。

## 2026-07-11 P4 独立 Critic Agent 调研

### 本地源码事实

- `src/agents/knowledge/evidence_critic.py` 当前只接收工具调用数、成功证据数、失败工具数、替代工具和剩余步数。
- 规则 Critic 只要看到一条成功且非空的工具结果就 `finalize`，不读取最终回答，也不做 claim-to-source 核验。
- `tool_call_count == 0` 时直接放行，因此未检索的直接回答不受证据约束。
- `react_runner._force_summary()` 在 max steps 后直接让生成模型总结，没有经过 Critic。
- 项目另有 `hallucination_check.py`：它使用 LLM 判断 groundedness，只在 `multi_channel_search()` 内调用，没有测试，复用同一个生成模型。
- `hallucination_check.py` 解析或模型调用异常时返回 `is_grounded=True, confidence=1.0`，属于 fail-open，不能作为高风险医疗门禁。
- 当前 Tool Registry 的多数 handler 返回自由文本答案；`ToolResult.content` 没有统一的 `source_id/text/score/metadata` 证据契约。
- Trace 只保存最多 200 字的 observation summary，适合排障，不足以作为离线 claim-level 事实核验的完整证据输入。
- P3 Benchmark MVP 已有确定性工具、检索、规则和 Agent 指标，但 fixture 不是系统质量 baseline，也没有人工标注的 Critic 决策标签。

### 外部研究结论

- Anthropic《Building effective agents》：先用最简单、可组合的模式；Evaluator-Optimizer 只适合标准清楚且迭代能产生可测收益的任务；Agent 循环必须有停止条件。
  - https://www.anthropic.com/engineering/building-effective-agents
- Anthropic《Demystifying evals for AI agents》：Agent 评估应组合 code-based、model-based 和 human graders；优先使用确定性 grader，LLM grader 必须用人工专家校准。
  - https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- LangGraph 官方文档：Evaluator-Optimizer 可用独立 evaluator 节点、结构化输出和 conditional edges；`RemainingSteps`/recursion limit 可实现有界循环；subgraph 可使用独立状态 schema。
  - https://docs.langchain.com/oss/python/langgraph/workflows-agents
  - https://docs.langchain.com/oss/python/langgraph/use-subgraphs
- CRITIC（ICLR 2024）：有效自我修正依赖搜索、解释器等外部反馈；关键不是再问模型“你是否正确”，而是让 Critic 接触可核验环境证据。
  - https://arxiv.org/abs/2305.11738
- 《Large Language Models Cannot Self-Correct Reasoning Yet》：没有外部反馈的 intrinsic self-correction 可能无法改善，甚至降低推理表现。
  - https://arxiv.org/abs/2310.01798
- MT-Bench LLM-as-a-Judge：强模型 Judge 可扩展，但存在 position、verbosity、self-enhancement 和有限推理能力等偏差。
  - https://arxiv.org/abs/2306.05685
- 医疗场景研究结论并不统一：部分专门任务可获得较高人机一致性，另一些患者问答安全评估中 AI Judge 与专家一致性较低；高风险医疗结论仍需要专家标注校准，不能把单一 Judge 当最终真值。
  - https://www.nature.com/articles/s41746-025-02005-2
  - https://aclanthology.org/2025.bionlp-1.19/

### 架构决策

- 不采用“每条回答都由第二个 LLM 无限反思”的重型方案。
- 保留确定性 Evidence/Safety Gate，负责权限、空证据、工具失败、引用格式、来源 ID 和高风险硬规则。
- 新建独立 Critic Agent/子图，先用于离线 Benchmark 和 shadow 记录；仅对用药、急症、诊断倾向等高风险回答在线触发。
- Critic 必须读取结构化 EvidencePacket，而不是只读取生成模型的自由文本 observation。
- Critic 每次最多一次评价、最多触发一次补检索，随后必须结束；最终动作扩展为 `finalize/retrieve_more/safe_fallback/human_review`。
- 第一阶段不允许 Critic 自行修改最终答案；它只给结构化判定和补检索建议，由 Runner 执行确定性路由。
- 在具备人工标注集和混淆矩阵前，shadow 分数不能直接作为所有在线回答的硬拦截依据。

## 2026-07-11 纯本地 P6-P8 决策

- P5 Hybrid Retrieval 明确延期：Chroma 当前无真实 collection 和 relevance 标签，无法做可信 BM25/Dense/RRF 对照。
- P6 改为本地依赖收敛：彻底删除 `pymilvus`、Milvus 配置、Milvus client/store、etcd、Attu 和 compose 服务；Chroma 成为唯一向量后端。
- 历史数据库字段 `milvus_doc_id` 不能静默保留为当前事实；实施时应通过迁移改成后端中性的 `vector_doc_id`，或明确废弃并验证无调用方。
- MinIO 不是 Chroma 依赖；它是否保留只取决于文件上传功能，应改为可选 profile，不能随 Milvus 一起误删。
- Neo4j 同样改为可选增强能力；最小 API 启动和文档/记忆的 Chroma 路径不应强制等待它。
- 不建设 GitHub Actions 或远程 CI；使用本地 PowerShell 脚本完成安装、单测、compileall、smoke 和停止服务。
- P7 聚焦本地运行加固：依赖检查有界超时、API 不返回完整 traceback、最小/标准运行模式、成功/失败/证据不足 trace。
- P8 不补前端，也不铺多个空壳 Worker；完成一条药物安全端到端演示，将检索、Critic、trace 和 Benchmark 串成可复现闭环。

## 2026-07-11 P0.5 根因与实施边界

- `doc_rag.py` 的无命中路径返回非空提示文本，而 `react_runner.py` 使用字符串 truthiness 判断证据，导致“未找到”也可能被计为成功证据。
- Chroma 健康检查当前只验证 heartbeat；本地只读检查为 0 collection / 0 segment / 0 embedding，不能标记 evidence-ready。
- `hallucination_check.py` 异常时返回 grounded=true，属于 fail-open；`force_summary` 也绕过 Evidence Critic 直接给用户。
- `call_drug_agent` 调用的 Drug Agent 为 `tools=[]` 模型裸答，高风险用药问题在受控 evidence 路径接通前必须禁用。
- REST/SSE 返回 traceback，`/health/deps` 返回原始异常字符串；会泄漏本地路径、连接信息和内部实现。
- trace 当前保存直接 user/session 标识、thought、arguments、observation；若干 audit/store/worker 日志还会输出患者内容。
- 文档存在 GMV/订单/AOV 等串项目块；需要单一 CURRENT_STATUS/evidence manifest 作为当前事实源。
- 实施边界：本轮只补最小 `has_evidence`/`evidence_count` 语义与确定性门禁，不提前实现完整独立 Critic Agent。

## 2026-07-11 P0.5 独立复核新增发现

- Evidence reviewer 确认 `hallucination_check.py` 对 Judge 字段做宽松强转：字符串 `"false"` 与非有限 confidence 可绕过 fail-closed，属于必须修复的放行漏洞。
- 处方检查当前把“检查正常执行”误当作外部证据；剂量/配伍/过敏/重复均零命中时仍可能得到正 `evidence_count`。
- Fusion 的可选 NL2SQL 仍消费字符串兼容接口，失败/无数据提示可能被计入来源；应只消费显式 `evidence_count`。
- Doc/Graph raw 路径吞掉真实后端异常并返回空列表，导致 failed 被记为 empty、Registry fallback 不触发；最终回答虽已安全降级，但 trace/降级语义不正确。
- Drug 安全阻断目前只覆盖 Supervisor 包装层；模块级 `create/get_drug_agent` 仍可构造无工具模型 Agent。P0.5 要求应覆盖模块级入口。
- `KNOWLEDGE_AGENT_MODE=framework` 是受支持的旁路，会跳过本轮 ToolResult/Evidence Critic/max-step 门禁；若继续保留，不能声称整个 Knowledge 路径具备 P0.5 保证。当前倾向在本基线下 fail-closed。
- REST/SSE/health 当前主调用点没有直接 traceback 泄漏，但 `ApiError`/`BizException` 可携带任意公开 message，错误层缺少 code 到稳定公开文案的中心映射。
- Trace v2 已丢弃 thought/arguments/observation/raw IDs，但 node/tool/event 等保留字段只有字符正则；应区分随机 trace ID 与低基数内部名称，对内部名称做枚举/已注册值净化。
- `replay_trace.py` 会原样格式化旧 v1 trace 的保留字段，可能重新输出历史敏感字符串；需在读取或格式化边界净化，不能改写历史文件。
- `docs/CURRENT_STATUS.md` 尚未记录最终 fresh 验证，存在无效测试引用和工作 ID 冲突；根 README 仍应只指向唯一事实源。
- `src/core/error_response.py`、`src/agents/knowledge/safety.py` 目前为 untracked 且已被 tracked 源码导入；这是未来形成补丁/提交时的可交付阻断。`docs/` 被既有 `.gitignore` 忽略则是文档版本化限制，不等同于当前本地运行失败。
- 生产代码仅在 Knowledge Worker 内部无参构造 `AgentTracer()`，没有把用户输入作为 trace_id 传入；因此 trace_id 应保留随机关联能力，重点收紧 node/tool/fallback/event 等会接触模型工具名的低基数字段。
- 当前生产 trace 节点集合可收敛为 `runner_start/run/decide/evidence_critic/final_answer/tool_call/max_steps`，工具集合为 Registry 的 5 个已知工具，event code 也来自 Runner 固定常量；未知值可安全降为 `unknown`/`None`。
- `CURRENT_STATUS.md` 引用的 `test/test_inquiry_graph.py` 不存在；当前只有 `test/test_memory_loop.py` 覆盖部分 Inquiry 节点行为，没有独立拓扑测试，manifest 必须如实降级。
- 根计划与详细计划的 P05 ID 映射不一致：详细计划使用 A-H（F=trace、G=manifest、H=验证），根 `task_plan.md` 目前压缩为 A-G。收尾时应统一为详细计划的 A-H。
- `11-local-p6-p8-roadmap.md` 虽声明不维护当前状态，仍保留 `125 passed` 与“当前下一步”标题；应删除易过期数字并改为历史路线说明，只引用 `CURRENT_STATUS.md`。

## 2026-07-11 P0.5 最终验收结论

- `ToolResult.has_evidence` 不再对 `evidence_count=None` 做字符串 truthiness 兼容；未知证据统一 fail-closed。生产 5 个 Registry handler 均显式返回 `ToolPayload`。
- `review_prescription_with_evidence` 在证据计数为 0 时于报告模型调用前直接返回固定安全文案；legacy wrapper 和直达 payload 均不能取到零证据模型报告。
- Knowledge legacy framework 的 mode/create/get 三个入口与 Drug create/get/Supervisor 入口均被阻断。
- Judge 必须提供严格 bool、有限 0..1 confidence、`list[str]` unsupported_claims，且非空 unsupported claims 强制 grounded=false。
- Replay CLI 对 direct script、missing/malformed/permission 错误、legacy v1、文件列表和 trace ID 均采用稳定净化；任意 UUID 不再作为 trace ID 保留。
- REST/SSE/health、Loguru、feedback audit、trace JSONL、legacy replay 和 Uvicorn 默认 access logger 均有 canary 门禁；真实 Uvicorn smoke 未泄漏 path/query。
- 最终 fresh 全量为 `205 passed, 3 skipped, 1 warning`；compileall、源码/文档扫描、manifest 校验、Chroma readiness 和 diff check 通过。
- 最终独立 reviewer 对当前 working tree 给出 `READY`，Critical 0、Important 代码问题 0。
- 当前不是提交完成态：关键新增模块、测试和 `docs/CURRENT_STATUS.md` 仍 untracked。未来获授权提交时必须显式选择相关路径，不能使用只包含 tracked 文件的 `git commit -a`。

## 2026-07-11 Git 收敛审计发现

- 当前工作区是一组连贯交付：P0.5 安全基线、唯一状态文档/执行 ledger，以及用户提供的 React/Vite mock-first 资产；用户已明确允许全部提交。
- `app/` 自带 `.gitignore`，`node_modules`、构建缓存与输出不会进入提交；源码和 lockfile 体量正常。
- `app.zip` 约 321 KB，可由普通 Git 跟踪；它与 `app/` 内容重复，但用户要求“都可以提交”，本轮保留两者并在提交信息中明确资产性质。
- 提交前仍需完成秘密/路径哨兵扫描、后端全量验证和前端 build，不能仅依据此前 P0.5 的测试记录提交。
- `app.zip` 内的 `.env` 只包含 mock 开关和 localhost API base，未发现凭据；压缩包内没有 node_modules/dist，普通 Git 跟踪风险可接受。
- 根 `docs/` 体量约 337 KB，且包含后续 P6-P8 的权威计划输入。既然用户授权全部提交，继续忽略这些文件会降低新窗口与未来 checkout 的可恢复性，因此改为整体跟踪 docs。
- 后端安全基线已经形成独立提交 `5a5239e`；前端原始资产形成独立提交 `c1f29bb`，两者边界清晰。
- React/Vite 资产当前不是可构建交付物：TypeScript 类型/API 契约漂移导致 build 失败，ESLint 为 74 errors/24 warnings，npm 依赖审计报告 20 个漏洞。P6-P8 goal 必须继续排除前端集成，避免范围膨胀。

## 2026-07-11 P6-P8 Goal 基线发现

- 当前唯一事实源仍是 `docs/CURRENT_STATUS.md` 与当前源码/实测；两份旧 implementation plan 和 `11` 路线仅作为设计输入。
- 已验证起点满足用户前置条件：`feat/memory-loop`、HEAD `c52de31`、干净工作区。
- `CURRENT_STATUS` 明确 P0.5 已封住工具空证据、Judge fail-open、max-step 模型总结、Drug/framework 旁路和公开错误/trace/log 泄漏；P4-AB/P7 改造不得破坏这些已验收不变量。
- 旧 P6 计划把 Alembic `down_revision` 和 Python 解释器写死；本轮必须读取实际 migration graph、动态发现并验证 Python 3.11。
- P4-AB 的关键缺口不是再增加模型调用，而是先建立稳定 EvidencePacket、引用映射、角色权限上下文和唯一确定性 Gate，再让 P4-C Critic 仅提供有界结构化路由建议。
- P8 fixture 不能复制预填 observation 冒充执行；scripted model/tool 仍必须走生产 `ReActToolRunner`、Gate、Critic 路由、trace 与 Benchmark/report。
- `requirements.txt` 当前是约 200 行环境冻结清单而非直接依赖清单；其中仍有 `pymilvus==2.6.10`，而源码的实际顶层依赖集合明显更小。P6 应保留现有兼容版本、删除未直接使用的冻结噪声，并用全新 Python 3.11 venv 证明传递依赖完整。
- 现有 `.venv` 虽能通过 205 项测试，但没有安装 Alembic；因此它不能证明 `requirements.txt` 的干净可重建性，也不能执行 migration 验收。
- Alembic 源码链当前末端是 `56b80cf07752`，旧计划硬编码该值目前恰好与源码一致，但本轮仍必须由安装后的 `alembic heads` 实测确认后再生成新 revision。
- 当前 Milvus 运行时残留集中在 `requirements.txt`、`.env.example`、`src/core/config.py`、两个 `src/infra/milvus_*` 模块、Compose 的 etcd/Milvus/Attu 及少量生产注释；历史初始 migration 中的 `milvus_doc_id` 必须保留以支持可逆 rename。
- 当前 Compose 对未知 `files`/`graph` profile 不报错；验证不能只看 exit code，必须检查默认服务恰为 PostgreSQL/Redis、profile 分别只增加 MinIO/Neo4j。
- 本机已有 PostgreSQL/Redis healthy，可用于 P6 的唯一临时数据库迁移往返；必须创建随机库名并在 finally 中只删除该库，严禁指向默认 `medical_db`。
- 当前 max-step 已是固定安全响应且不额外调用 LLM；P4-AB 的 `force_summary` 验收应证明所有类似候选路径走同一 Gate，而不是恢复旧的自由总结实现。
- SQL validator 只做字符串级检查，审计复现可放行整行/JSON PII 导出、超大 LIMIT、`unlimited` 误判和 `current_setting(...)`；这些必须在 P4-AB 先写 RED 后修复。
- P6 clean install 证明短直接依赖清单可解析并在 Windows/Python 3.11 找到所有 wheels；传递依赖会由 pip 解析，不能再用旧 `.venv` 的已安装集合代替可重建性证据。
- 旧 `.venv` 的 LangChain/LangGraph 已漂移到 `langchain 1.3.12`、`langchain-core 1.4.9`、`langgraph 1.2.8`、`langgraph-prebuilt 1.1.0`，高于 requirements 中的声明版本；旧环境测试全绿因此掩盖了测试 helper 对新版 `ToolRuntime.tools` 参数的耦合。
- 保持“不借机升级”的正确处理是让测试使用 1.0.9 与 1.1.0 都支持的最小 ToolRuntime 构造，而不是把五个直接依赖整体抬升到旧环境的偶然版本。
- PowerShell 5.1 的 `Get-Command python -CommandType Application` 在本机返回 3 项；直接读取 `.Source` 并绑定为字符串会拼接为无效路径。显式命令名必须取解析顺序首项，自动发现必须逐候选验证。
- 只验证 `Scripts/python.exe` 的版本不足以证明目录是 venv；必须校验 `pyvenv.cfg`、`sys.prefix != sys.base_prefix` 且 `sys.prefix` 对应目标目录，否则 `pip install` 可能污染全局 Python。
- 为兼容旧 `.env` 而设置全局 `extra=ignore` 会掩盖 `DB_PASSWROD` 等关键拼写错误；兼容范围必须只限 dotenv 中三个已删除 Milvus 键，其他未知配置继续 fail-fast。
- P6 完成后运行时源码、直接依赖和 Compose 已无 Milvus backend/client/service；允许保留的 Milvus 名称仅限历史初始 migration、可逆 downgrade/迁移测试以及明确标记的历史文档，不应做破坏性全仓替换。
- PostgreSQL 对 `op.alter_column(..., comment=..., new_column_name=...)` 生成先 COMMENT 后 RENAME 的事务 DDL；随机数据库 sentinel 实测证明 upgrade/downgrade/re-upgrade 均保留同一列数据和精确 comment。
- 迁移测试不能通过 `get_heads()[0]` 查找某个历史目标 revision，否则下一次合法 migration 会让测试加载错误 module；应按固定 revision ID 验证该 migration 自身，同时把“全图仅一个 head”作为独立不变量。
- Windows PowerShell 5.1 调用 `python -c $code` 会丢失嵌入双引号，文本管道还可能用默认编码把非 ASCII 源码降级为 `?`；复杂一次性 Python 验收应经 stdin 传入纯 ASCII 源码，并用 `\uXXXX` 表达 Unicode 期望。
- P6 task review 暴露的缺陷均位于 setup 防污染和测试未来可维护性；最终 P6-A/P6-B reviewer 均为 Critical 0、Important 0。P7 尚未实现 minimal/standard 和 health timeout，不能因 P6 Compose/setup 通过而提前宣称本地运行闭环完成。

## 2026-07-11 前端展示能力规划：首轮事实

- 当前公开 HTTP 路由只有 `GET /`、`GET /health`、`GET /health/deps`、`POST /api/v1/chat`、`POST /api/v1/chat/stream`。
- `/health/deps` 是当前唯一可直接支撑前端“系统能力/依赖状态”展示的诊断接口。
- `AgentTracer`、`scripts/replay_trace.py`、离线 Benchmark、Evidence Critic、幻觉检测和 Knowledge feedback 均存在源码能力，但当前没有对应 HTTP Router，不能在前端直接假设可用。
- Trace 已按安全基线去除 thought、患者原文、完整参数和原始 observation；即使未来开放，也应只作为开发演示能力，不能放进患者主界面。
- 后续设计必须区分患者产品体验与面试演示/开发诊断，避免将数据库、Redis、向量库、Neo4j 状态和内部 trace 暴露给普通患者。

### 第二轮契约核对

- 所有 HTTP 响应均由中间件附带 `X-Trace-ID`；SSE `error` 事件也返回同一类 API 请求 trace ID。它适合错误页的“请求编号”，但不是 Knowledge `AgentTracer` 的执行 trace ID。
- Knowledge Agent 的内部 `ReActResult.trace_id` 目前只写日志和 JSONL，不进入 chat JSON/SSE；若要展示执行时间线，后端必须新增受保护的摘要接口或在结构化事件中返回关联 ID。
- Agent trace v2 只保留节点、工具枚举、状态、耗时、重试、fallback、evidence count 和 event code，不保存患者原文、模型答案、thought、arguments 或 observation，适合开发演示摘要。
- `scripts/replay_trace.py` 和离线 Benchmark 都是 CLI/文件能力。Benchmark 可展示工具选择、权限违规率、检索 Recall/MRR、成功/超时/fallback、步数、P50/P95 和规则通过率，但 fixture 报告必须醒目标记“不是生产质量基线”。
- Inquiry 内部确实有首轮急症识别、症状标准化、候选疾病、问诊阶段、科室与检查建议；当前 chat 契约只返回自由文本，没有结构化字段或 SSE 事件，前端不得自行解析文字还原这些状态。
- 急症检测由 LLM 首轮判断，解析/调用失败时当前流程继续普通问诊；因此前端不能显示“急症检测已通过”或“无风险”，只能保留静态 120 兜底，未来结构化 emergency 事件应采用最高优先级。
- PostgreSQL 已有患者、问诊记录和知识反馈表及内部读写函数，但没有患者/历史/反馈 HTTP Router。匿名前端也没有可验证的持久化历史能力。
- `/health/deps` 会暴露 PostgreSQL、Redis、MinIO、向量库和 Neo4j 的详细状态；这些名称只适合开发演示页，患者端最多映射为“问诊服务/证据服务可用或降级”。

### 用户范围决策

- 用户选择方案 C：主要建设独立面试演示/开发诊断控制台。
- 控制台应突出受控 Agent 工作流、健康与依赖、脱敏 Trace、工具调用、Evidence Critic、Benchmark 指标和失败降级，不扩张患者端业务页面。
- Trace/Benchmark 当前缺 HTTP API，完整展示需要新增薄的、只读且默认关闭的 demo API；不得让浏览器直接读取服务器文件系统。

### 方案 C 最终设计决策

- 采用同一 React/Vite Web 工程中的独立 `/demo` 路由，不建设 Electron、React Native、原生移动端或第二套前端工程。
- `/` 患者问诊页保持独立；Demo 页面 lazy load，不复用旧 `DashboardLayout`、AuthGuard、Mock Service 或旧 Agent 管理后台页面。
- Demo API 为 capabilities、status、traces list/detail、benchmarks list/detail 六个 GET；默认开关关闭且不进入 OpenAPI。
- Trace 只展示 v2 白名单元数据；Benchmark 不返回 query、answer 或文档内容；fixture 必须显著声明不是生产质量基线。
- API request trace ID 与 Agent trace ID 当前没有关联，UI 必须分别标注且不得猜测关联。
- `/health/deps` 的 vector `ok` 与 `ready` 语义不同：`ok=true, ready=false` 是服务可用但证据未就绪，不能显示为全绿。
- 当前 `app/` 复验为 6 files / 33 tests passed，lint exit 0，build exit 0；当前 OpenAPI 仍只有 chat、chat/stream、health、health/deps。
- 360px 使用抽屉和纵向 Trace 时间线；Benchmark 的 `null/not_evaluated` 显示“未评估”而不是 0。
- BrowserRouter 深链部署需要 SPA fallback；旧 `app/docs/00-10` 应作为 legacy，不得当当前产品事实。
- 安全审计发现 ChatRequest 完全信任客户端 `user_id/patient_id`，可能加载患者上下文、读写长期记忆和问诊状态；因此 `/demo/live` 默认必须门禁，不能靠前端随机 ID 宣称安全匿名或认证隔离。

## 2026-07-12 面向面试的 Agent 测试研究

- 当前测试并非从零开始：Tool Registry、ReAct、Memory、NL2SQL、安全错误协议、Trace/Replay、Critic、Benchmark 和本地 Demo 均已有较强资产。
- 简历五点中最薄弱的是第 1 点：缺少 Redis active marker 直达 InquiryGraph、REST/SSE 一致性、TTL/清理和 StateGraph 三入口的独立测试。
- `route_dispatcher()` 的三入口真实为：首轮 `load_context`、存在 `pending_ask_symptoms` 时 `parse_answer`、其余后续轮次 `extract_symptoms`。图包含 dispatcher 和 9 个业务节点。
- 现有 Benchmark 明确区分 fixture/live，但本地 live demo 仍只做 preflight，尚未配置真实执行；fixture 只能证明评分链路和失败识别，不能作为模型 baseline。
- 当前 `CURRENT_STATUS.md` 把独立 Critic 标为仅设计，但源码已有 `critic_agent.py`、`critic_models.py`、`critic_policy.py`，近期提交也包含独立 Critic、Runner 路由和校准资产。后续实施测试计划时必须先做 T0 状态同步，不能直接依据任一单一文档夸大。
- LangChain/LangSmith 官方将 Agent eval 分为 final response、single step 和 trajectory；轨迹匹配支持 strict、unordered、subset、superset，适合映射本项目的唯一安全顺序、多路检索和越权工具约束。
- OpenAI 官方建议先用 trace grading 定位工作流问题，再把已知“好行为”沉淀为可重复 dataset/eval run。
- Anthropic 建议组合 code-based、model-based 和 human graders，优先使用确定性 grader，并通过阅读 transcript 校验 grader 本身是否错误拒绝合理路径。
- tau-bench 采用最终状态验证并提出 `pass^k`，说明 Agent 测试不能只跑一次；本项目面试版适合每条 live case 重复 3 次，高风险 case 重复 5 次。
- Ragas 当前同时提供 RAG 指标和 Agent/Tool 指标，但没有真实 relevance 标签、live observation 和 Judge 校准前，不应报告 RAGAS 数字。
- MCP 官方安全材料强调输入 schema、权限、超时、输出验证、审计和最小权限；可直接用于补充 Tool Registry 的 oversized input、prompt injection 和跨角色测试。
- 推荐不新增重型评测平台，而是扩展现有 `src/evaluation`：确定性测试负责规则，版本化数据集负责行为，少量 live suite 负责真实模型，证据包负责面试展示。

### 本轮检索来源

- https://docs.langchain.com/langsmith/trajectory-evals
- https://developers.openai.com/api/docs/guides/agent-evals
- https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- https://github.com/sierra-research/tau-bench
- https://gorilla.cs.berkeley.edu/leaderboard.html
- https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/
- https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices
- AnySearch 中文检索结果仅用于判断面试关注点，不作为本地实现事实。

### 方案 C 正式文档

- `docs/superpowers/specs/2026-07-11-agent-demo-console-design.md`
- `docs/superpowers/plans/2026-07-11-agent-demo-console.md`
- `app/docs/12-Agent演示诊断控制台设计与Goal.md`

## 2026-07-12 P6-P8 Goal 最终发现

- 旧计划中的固定 migration revision 与硬编码 Python 路径只能作为历史输入。实际迁移链由 Alembic 推导为 `56b80cf07752 -> 8b4e1f7ca2d9`；setup 必须逐候选验证 Python 3.11 和真实 venv 隔离。
- Chroma-only 的完成定义不仅是删除 `pymilvus`：还必须删除当前 Milvus client/store/config、Compose 的 Milvus/etcd/Attu 与 volume，同时保留初始 migration、downgrade 和历史说明所需旧名称。
- Compose 对未知 profile 可能仍返回成功，可靠验收必须比较 resolved service 集合：default 仅 PostgreSQL/Redis，files/graph 各自只增加 MinIO/Neo4j。
- EvidencePacket 的核心安全边界是原始证据与 LLM 生成文本分离、稳定 source/evidence ID、引用映射、角色权限和冻结快照；仅依赖非空文本或 evidence_count 无法处理非法引用、冲突与来源冒充。
- 唯一确定性 Gate 必须位于所有候选答案出口前。direct-final、max-step、force-summary、Judge 异常和补检索后的答案若各自有旁路，会重新引入 fail-open。
- 独立 Critic 只能提供有界路由建议：不调用工具、不改写答案、不提升权限；每请求最多一次 Critic、一次补检索，补检索后回到 Gate 并终止。
- synthetic calibration 可验证 confusion matrix、macro-F1、unsafe false-negative、over-block、unsupported-claim 与 latency 计算链路，但不能替代真实专家校准；因此当前 `enforcement_eligible=false` 是必要事实，不是未完成缺陷。
- P8 的可信性来自 scripted model/tool 仍真实执行生产 Runner、Registry、Gate、Critic routing、AgentTracer 和 Benchmark/report；复制预填 observation 只能证明序列化，不能证明生产链路。
- 本机代理会影响 localhost 的 urllib/curl 结果；本地 smoke 应显式禁用环境代理。公开 health/error/trace/log 仍需只输出稳定字段，不能把原始异常、连接串或本机路径作为诊断便利泄漏出去。
- 最终 fresh 验收为 Python 3.11.9、`1034 passed, 6 skipped`、Alembic 隔离往返、Compose 三配置、真实 minimal/standard、P8 4/4、Milvus allowlist/隐私/manifest/diff 全通过。
- live 尚未配置真实执行，fixture 与 synthetic 数据不构成临床或生产 baseline；未读取、删除或重写历史私有 trace/log/data。
- 当前共享工作区存在其他并行任务修改。安全做法是按本 Goal hunk 精确暂存和提交，不能为了“git status 干净”回滚、stash、删除或误提交不属于本 Goal 的用户工作。

## 2026-07-12 `15d439b` 补充发现

- ClaimCitation 只与 EvidencePacket 精确相等仍不够：若最终自由文本不绑定 claim，合法引用仍可包装任意医疗结论。当前最保守边界是非低风险答案仅允许确定性 claim renderer 的原字符串输出。
- 通用 Graph/SQL 记录的列名受查询或模型控制，不能因为出现 `claim_key/claim_value` 就升级为可信 provenance；在专用可验证 adapter 前必须无 claim 并 fail-closed。
- 版本化评测不能在运行时偷偷修补 dataset，也不能把任意自定义 dataset 硬编码成 v2。dataset name/version/path/size/hash/case_count 必须来自同名 manifest 并在执行前校验。
- P8 “有来源药物科普”不能用无语义的 `supported=true` 占位 claim；v2 使用明确的虚构药物相互作用风险与专业评估 claim，再由生产 Gate 确定性渲染。
- 最终 fresh 证据为 Python 3.11.9、`1001 passed, 4 skipped`、Alembic sentinel 往返、Compose 三配置、minimal/standard 生命周期、P8 4/4、Milvus 精确 allowlist 6 文件和隐私/manifest/diff 检查。
- 子代理平台 429 是当前最终 review 的外部限制，不能把“已安排”写成“已通过”；在 Critical/Important=0 的实际结论返回前，完成状态仍为 pending。

## 2026-07-12 P6-P8 主线程最终审计发现

- 只在纯 Gate 测试原字符串比较不够；若生产 Runner 在 Gate 前调用 `.strip()`，前导空格、尾随换行和 NBSP 会被消除后放行。安全边界必须保留非空模型原文，仅对全空白答案使用固定兜底。
- 原始异常即使暂时不会被 Runner/trace 输出，也不应进入共享 `ToolResult`；治理层应只保留稳定错误类型和固定消息，避免未来调用方意外暴露 `str(exc)`。
- Milvus allowlist 的口径必须说明扫描模式：同时匹配 Milvus/pymilvus/etcd/Attu 时，`scripts/verify_local.ps1` 因保存残留检测模式而属于合法命中，因此广义 allowlist 是 7 个文件；运行时依赖和服务仍为 0。
- Docker CLI 存在不等于 engine ready；standard 首次实跑因 Docker Desktop 未启动而失败，启动 engine 并确认 `docker info` 后原命令通过。生命周期脚本正确 fail-fast，未留下半创建资源。
- final `dd0aa8c` 的 fresh 证据为 Python 3.11.9、`1004 passed, 4 skipped`、final-head Alembic 往返、Compose 三配置、minimal/standard smoke、P8 4/4、live exit 20、隐私/manifest/raw-exception/diff/资源残留扫描通过。
- 按用户最新指令，最终结论来自主线程逐项复审而非新子 agent：发现的 2 个 Important 均已修复，复审后 Critical=0、Important=0。
