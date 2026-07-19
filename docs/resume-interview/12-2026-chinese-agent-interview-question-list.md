# 2026 中文大厂 Agent 面试题全集

> 整理日期：2026-07-11。来源包括 Exa、AnySearch 与本机 Chrome 实际抓取的中文面经和题库。题目经过归类、去重和项目化改写，不代表每一道都来自单一公司原题。
>
> 当前项目事实以 [`../CURRENT_STATUS.md`](../CURRENT_STATUS.md) 为准。本题单同时包含“项目可答题”和“理论扩展题”，不能把理论知识说成项目已实现。

## 使用方法

建议按四层准备：

1. 先回答结论，控制在 20-30 秒。
2. 再映射到天宫项目的具体模块、字段或安全边界。
3. 面试官继续追问时，再谈 Trade-off、失败案例和下一步。
4. 每道项目题至少准备一个代码位置、一个测试证据和一个限制。

## 一、项目总览与真实性拷打（20 题）

1. 请用 30 秒介绍这个项目，它解决了什么问题？
2. 为什么选择医疗问诊场景，而不是普通客服或知识库问答？
3. 你的项目究竟是 Agent、Workflow，还是 RAG 应用？
4. 项目中哪些决策由代码控制，哪些决策由 LLM 控制？
5. 你个人负责了哪些模块，哪些模块不是你实现的？
6. 项目最难的三个问题是什么？
7. 项目中最有代表性的 bad case 是什么？如何定位？
8. 如果现在重新设计，你会删除或重写什么？
9. 为什么没有把所有流程交给一个 ReAct Agent？
10. 为什么不是普通 Prompt Chain？
11. 项目当前离生产可用还差什么？
12. 项目是否做过真实模型、Redis、Neo4j 的集成压测？
13. 如何证明简历上的每条描述都能在代码中找到证据？
14. 当前 Benchmark 能证明什么，不能证明什么？
15. 项目有没有真实医疗数据或医生验证？
16. 为什么项目名里不再强调“多智能体”？
17. Supervisor / Worker 是否等于多 Agent 自主协作？
18. 当前前端完成到什么程度，能否称为 AI 全栈？
19. 项目最重要的安全边界是什么？
20. 如果只能保留一个亮点，你会保留哪个，为什么？

## 二、Workflow、LangGraph 与状态机（20 题）

1. Workflow 和 Agent 的本质区别是什么？
2. 为什么使用 LangGraph，而不是手写 while 循环？
3. 为什么使用 StateGraph，而不是 LCEL Chain？
4. 当前图有多少节点？“9 个业务节点 + dispatcher”怎么理解？
5. 三个动态入口分别是什么？为什么需要动态入口？
6. State 中保存哪些字段？哪些内容不应该只放在 messages 中？
7. 节点之间如何传递状态？如何避免节点互相隐式依赖？
8. 条件边如何决定继续追问、输出结论或安全终止？
9. 为什么急症识别必须在流程前置？
10. 如何设计工作流的中断、恢复和幂等？
11. Redis 活跃问诊标记解决了什么问题？
12. 如果用户问诊中途突然问天气，如何处理？
13. Redis 标记过期、丢失或误设置会发生什么？
14. 如何避免 Supervisor 每轮重复分类造成路由漂移？
15. StateGraph 的 checkpoint 和业务数据库持久化有什么区别？
16. 如何测试图的拓扑、条件边和终止条件？
17. 如何防止工作流节点重复执行产生副作用？
18. Human-in-the-loop 应该插在哪些节点？
19. 如果图版本升级，旧 checkpoint 如何兼容？
20. 如何把该问诊图迁移到保险理赔、客服或风控场景？

## 三、ReAct Runner 与动态工具选择（20 题）

1. ReAct 的核心循环是什么？
2. Thought、Tool Call、Observation、Next Action 在代码中如何对应？
3. 为什么 ReAct 只放在 Knowledge Worker？
4. LLM 输出的 Action JSON 如何解析和校验？
5. 模型输出 Markdown 代码块时如何兼容？
6. 模型输出非法 JSON 时系统怎么处理？
7. 未注册工具为什么必须拒绝？
8. 如何检测同一工具、同一参数的重复调用？
9. `max_steps=4` 为什么是 4？如何校准？
10. 达到 max_steps 后为什么不能再让模型强制总结？
11. 工具失败信息如何作为 Observation 回填？
12. 参数错误和服务超时应该采用同一种重试策略吗？
13. 工具失败后，什么时候重试，什么时候换工具？
14. ReAct 和 Plan-and-Execute 分别适合什么任务？
15. 是否需要 Planner / Executor / Critic 三模型拆分？
16. 如何控制 ReAct 的 Token 和时延成本？
17. 如何评估工具选择是否正确？
18. 如何防止 Agent 利用改写参数绕过 SQL 安全规则？
19. 如果所有工具都失败，系统应该返回什么？
20. 当前 ReAct Runner 与 LangGraph 内置 Agent 相比有什么得失？

## 四、Tool Registry、Function Calling、MCP 与 Skills（25 题）

1. Tool Registry 解决了什么问题？
2. 一个生产级 ToolSpec 应该包含哪些字段？
3. 输入 schema 和服务端参数校验为什么都需要？
4. output schema 有什么价值？
5. 工具描述为什么会影响 LLM 的工具选择？
6. 如何避免两个工具描述过于相似导致误选？
7. 工具权限为什么要区分角色？
8. 为什么 patient 角色不能看到 NL2SQL 和处方审核工具？
9. 高风险工具为什么默认不自动重试？
10. fallback 白名单如何设计？
11. ToolResult 为什么要统一成功和失败结构？
12. `evidence_count` 为什么不能从非空文本推断？
13. Function Calling 的本质是什么？
14. JSON Mode、Structured Output 和 Function Calling 有什么区别？
15. MCP 和 Function Calling 有什么区别？
16. MCP 的 tools、resources、prompts 分别是什么？
17. 当前项目为什么只能叫 MCP-style Tool Registry？
18. 如果要改造成 MCP Server，需要增加哪些组件？
19. MCP Server 如何做认证、授权、超时和审计？
20. MCP 工具很多时如何做发现、筛选和按需加载？
21. Skills 和 MCP 有什么区别？
22. Skills 与 Tool Registry 如何配合？
23. A2A 和 MCP 的边界是什么？
24. 多 Agent 是否一定需要 A2A？
25. 如何设计工具版本、废弃和向后兼容？

## 五、Memory 与 Context Engineering（20 题）

1. Agent 的短期记忆和长期记忆分别是什么？
2. Redis Checkpointer 保存什么？ChromaStore 保存什么？
3. Checkpoint、Memory 和业务记录三者有什么区别？
4. 为什么不能把所有历史对话直接塞进上下文？
5. 长期记忆什么时候写回？
6. 为什么只写入高置信、非强制结束的问诊结论？
7. 跨会话召回如何按用户 namespace 隔离？
8. 客户端传入的 user_id 能否作为安全身份？
9. 记忆相似度阈值如何确定？
10. episodic 与 semantic memory 有什么区别？
11. 为什么 episodic 记忆要按日期衰减？
12. 180 天半衰期有什么依据？
13. 旧记忆和当前输入冲突时谁优先？
14. 如何防止错误结论污染长期记忆？
15. 如何删除或更正用户记忆？
16. 如何做记忆去重、合并和版本化？
17. 长期记忆如何影响候选疾病置信度？
18. Context Engineering 和 Prompt Engineering 有什么区别？
19. Lost in the Middle 如何缓解？
20. 如何评估记忆系统是否真的有收益？

## 六、RAG、GraphRAG、NL2SQL 与证据治理（30 题）

1. RAG 的完整链路是什么？
2. 为什么选择 Chroma，和 Milvus、FAISS、Qdrant 有什么差异？
3. Chroma heartbeat 和 evidence readiness 为什么要分开？
4. `/health` 与 `/health/deps` 的语义有什么区别？
5. 空 collection 为什么不能包装成“检索成功”？
6. Chunk 大小和 overlap 怎么选？
7. 固定长度切分、语义切分、父子分块各有什么优缺点？
8. Embedding 模型如何选型？
9. 余弦相似度、点积和欧氏距离如何选择？
10. Top-K 太大或太小分别有什么问题？
11. Query Rewrite 解决什么问题？
12. HyDE 解决什么问题，可能带来什么副作用？
13. Rerank 为什么可能让效果变差？
14. 稠密检索和稀疏检索分别适合什么？
15. BM25 + Dense + RRF 如何工作？当前项目是否实现？
16. 如何做增量索引、删除和版本更新？
17. 如何避免索引和源文档不一致？
18. GraphRAG 为什么适合医疗关系查询？
19. NL2Cypher 如何注入 Schema？
20. Cypher 生成失败后如何重试？
21. 如何限制 GraphRAG 只能读不能写？
22. NL2SQL 为什么危险？
23. SELECT-only、LIMIT、超时、PII 拦截分别防什么？
24. 为什么 SQL 被拒绝后不能让模型换种写法绕过？
25. 文档、图谱和 SQL 结果如何融合？
26. 什么是 evidence_count？为什么 unknown 要 fail-closed？
27. 当前规则 Evidence Critic 能做什么，不能做什么？
28. claim-to-source 和 citation validity 如何设计？
29. 多来源冲突时如何处理？
30. 幻觉检测器自身失败时为什么要 fail-closed？

## 七、后端治理、可靠性与安全（30 题）

1. Agent 工具调用有哪些错误类型？
2. 网络抖动、参数错误、权限错误如何分别处理？
3. 为什么只对幂等读工具自动重试？
4. 指数退避为什么还要加 jitter？
5. 单工具超时和整轮 Agent deadline 如何配合？
6. 如何设计工具熔断器的 closed/open/half-open？
7. fallback 到备用工具时如何保证语义等价？
8. 一个工具失败是否应该终止整个 Agent？
9. 如何返回部分结果并标注缺失信息？
10. 如何防止重试放大故障？
11. 如何限制每个会话的工具调用预算？
12. 如何做并发控制和背压？
13. FastAPI 异步调用工具时有哪些坑？
14. SSE 和 WebSocket 如何选？
15. SSE 中发生错误为什么 HTTP 状态可能仍是 200？
16. SSE 客户端如何处理断线重连和重复事件？
17. Redis 会话恢复如何保证幂等？
18. 公开错误为什么只返回 code/message/trace_id？
19. 为什么不能把原始异常 message 返回用户？
20. trace v2 为什么不保存 Thought、arguments、Observation 和答案原文？
21. trace 在脱敏后还能排查什么问题？
22. 如何设计 trace schema 版本兼容？
23. 日志里哪些患者字段绝对不能出现？
24. Prompt Injection 如何攻击 RAG 和工具调用？
25. 如何隔离外部文档中的指令与系统指令？
26. 如何防止越权读取其他患者记忆？
27. 客户端传 user_id 的风险是什么？
28. 医疗回答为什么需要拒答、警示和人工升级？
29. 如何设计模型供应商降级与熔断？
30. 如果线上出现“空库却回答正常”的事故，如何排查和修复？

## 八、Benchmark、Eval 与可观测性（25 题）

1. 为什么 Agent 项目必须有评测？
2. 当前 Benchmark MVP 能证明什么？
3. 为什么 fixture 不能当生产质量 baseline？
4. Golden Set 应该包含哪些字段？
5. 如何构造正常、边界、对抗和安全案例？
6. 检索层有哪些指标？
7. 生成层有哪些指标？
8. Agent 轨迹层有哪些指标？
9. Context Recall 与 Context Precision 有什么区别？
10. Faithfulness 和 Answer Relevancy 有什么区别？
11. Hit Rate、MRR、NDCG、Recall@K 分别适合什么？
12. 工具选择准确率如何定义？
13. 平均 step 数越少越好吗？
14. 如何统计重复调用阻断率和 fallback 触发率？
15. LLM-as-Judge 有哪些偏差？
16. 如何校准 Judge？
17. 为什么医疗场景需要人工抽检？
18. 离线评测、shadow 评测和在线强制 Gate 有什么区别？
19. 独立 Critic 和规则 Gate 如何分工？
20. 如何做评测数据版本化和回归门禁？
21. Trace、Eval、Guardrail 三者有什么区别？
22. 如何从线上 trace 中抽取 bad case？
23. 如何避免评测集泄漏到 Prompt 或开发过程？
24. 如何评估长期记忆阈值和 180 天半衰期？
25. 简历上什么时候才能写准确率或提升百分比？

## 九、数据存储与基础设施（20 题）

1. Redis 在项目中承担哪些职责？
2. Redis Checkpointer 和普通 Redis Hash 有什么区别？
3. Redis key 如何设计 TTL 和 namespace？
4. Redis 宕机时问诊流程如何降级？
5. PostgreSQL 存什么，为什么不全部放向量库？
6. 如何保证问诊结论落库和记忆写回的一致性？
7. 是否需要事务、Outbox 或补偿机制？
8. Alembic 迁移如何保证可逆？
9. 为什么把 `vector_document_id` 迁移为 `vector_doc_id`？
10. 数据迁移如何保留旧数据并验证？
11. Neo4j 适合什么数据，不适合什么数据？
12. 图数据库和关系数据库如何保持一致？
13. Chroma collection 如何命名和隔离？
14. Chroma `ok=true` 为什么不等于 `ready=true`？
15. 本地 Compose 为什么拆 default/files/graph profile？
16. 如何设计依赖启动超时和 readiness？
17. 如何避免开发环境的空数据造成假成功？
18. 如何做数据脱敏和测试 fixture？
19. 如何清理历史明文 trace，而不误删用户数据？
20. 如果未来要横向扩容，哪些本地组件需要替换？

## 十、AI 全栈、FastAPI 与前端（15 题）

1. 当前前端完成了哪些能力？
2. 为什么仍不能声称完整 AI 全栈生产系统？
3. React/Vite 前端如何调用 FastAPI SSE？
4. SSE 流式文本在前端如何增量渲染？
5. 如何展示工具步骤但不泄漏 Thought？
6. 如何显示 trace_id、错误态和安全降级？
7. 前端如何处理同一 session 的多轮问诊？
8. 如何防止用户重复提交造成并发请求？
9. 流式响应中如何实现停止生成？
10. CORS、反向代理和 SSE buffering 有哪些坑？
11. 如何测试流式 UI？
12. 为什么患者 Web 与 Agent 诊断控制台要分开？
13. 诊断控制台应该展示哪些脱敏元数据？
14. `/health` 和 `/health/deps` 如何在前端展示？
15. 如果投 AI 全栈岗位，下一步最值得补什么？

## 十一、LLM、Prompt 与模型基础（25 题）

1. Token 是什么？中文、英文和代码的 Token 有何差异？
2. 上下文窗口越大越好吗？
3. Temperature、Top-P、Top-K 分别控制什么？
4. Structured Output 为什么仍可能失败？
5. Prompt Engineering 与 Context Engineering 的差异是什么？
6. System Prompt、Few-shot、CoT 分别解决什么？
7. 为什么生产系统不应该持久化模型 Thought？
8. 大模型为什么产生幻觉？
9. RAG、微调和工具调用分别解决什么问题？
10. 什么场景适合微调，什么场景适合 RAG？
11. LoRA 的核心原理是什么？
12. QLoRA 如何节省显存？
13. SFT、DPO、PPO、GRPO 的区别是什么？
14. 为什么 SFT 轨迹中通常不对 Observation 计算 loss？
15. KV Cache 的作用是什么？
16. 如何降低首 Token 延迟和总响应延迟？
17. 如何做模型路由？
18. 简单路由是否应该使用大模型？
19. 如何设计模型供应商 fallback？
20. 如何统计 Token 和成本？
21. 长任务上下文爆炸怎么处理？
22. ReSum、滑动窗口和结构化状态各有什么区别？
23. 如何评价 DeepSeek 在该项目中的适用性？
24. 模型升级后如何做回归测试？
25. 为什么不能只依赖 Prompt 保证医疗安全？

## 十二、系统设计题（15 题）

1. 设计一个生产级企业知识库 Agent。
2. 设计一个支持百万文档的 RAG 系统。
3. 设计一个高并发 Tool Calling 平台。
4. 设计一个支持多模型路由、限流、熔断和成本统计的模型网关。
5. 设计一个可回放、可评估的 Agent Runtime。
6. 设计一个安全的 NL2SQL 服务。
7. 设计一个跨会话长期记忆系统。
8. 设计一个医疗问诊 Agent 的人工升级机制。
9. 设计一个 MCP Server 的认证和权限体系。
10. 设计一个多 Agent 协作系统，如何避免死循环和责任不清？
11. 设计一个 Agent 的灰度发布和回归评测系统。
12. 设计一个低延迟 SSE 流式 Agent 服务。
13. 设计一个知识库增量更新和数据保鲜系统。
14. 设计一个 Agent 线上事故排查体系。
15. 设计一个药物安全单链路演示，如何保证证据和拒答？

## 十三、传统后端补充题（20 题）

1. Python asyncio 的事件循环是什么？
2. `asyncio.gather` 和 TaskGroup 有什么区别？
3. `return_exceptions=True` 有什么风险？
4. FastAPI 依赖注入如何工作？
5. ASGI 和 WSGI 有什么区别？
6. 如何定位异步接口中的阻塞调用？
7. Redis 缓存穿透、击穿、雪崩分别是什么？
8. Redis 分布式锁如何正确释放？
9. 数据库事务隔离级别有哪些？
10. PostgreSQL 索引如何选择？
11. SQL 慢查询如何排查？
12. 如何设计幂等接口？
13. 限流有哪些常见算法？
14. 熔断和降级有什么区别？
15. 如何设计健康检查和 readiness？
16. Docker Compose profile 有什么用途？
17. 单体、模块化单体和微服务如何选择？
18. 如何做配置管理和密钥管理？
19. 如何设计结构化日志和 trace_id？
20. 线上接口延迟突然升高如何排查？

## 总计与复习优先级

本题单共 285 道，建议按以下优先级复习：

1. 必答：项目总览、Workflow、ReAct、Tool Registry、Memory、后端治理。
2. 高频：RAG、MCP/Skills、Benchmark、Trace、安全。
3. 岗位扩展：AI 全栈、模型基础、系统设计、传统后端。
4. 理论了解：A2A、多 Agent 协商、微调、Hybrid Retrieval；当前不能说成项目已实现。
