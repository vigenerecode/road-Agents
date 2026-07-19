# 中文 Agent 面试资料来源与趋势

## 检索说明

本轮使用三条路径交叉验证：

1. Exa：检索 2026 年中文大厂 Agent/RAG 面经，并抓取代表性全文。
2. AnySearch：按字节、阿里、腾讯、美团/快手/百度、LangGraph/RAG 五组关键词批量检索。
3. 本机 Chrome：实际打开卡码笔记、JavaGuide、腾讯云三篇页面，抽取章节标题和问句。

Playwright 默认浏览器二进制缺失，因此改用本机 Chrome 可执行文件完成浏览，没有下载额外浏览器。

## 代表性来源

### 中文面经与题库

- 字节 Agent 四面面经：https://notes.kamacoder.com/interview/llm/20260506bytedance.html
- 2026 Agent/大模型题库：https://notes.kamacoder.com/interview/llm/agent_interview.html
- 腾讯云 27 道 Agent 真题：https://cloud.tencent.com/developer/article/2668240
- JavaGuide AI 面试指南：https://javaguide.cn/ai/interview-questions/ai-interview-guide.html
- 字节/腾讯/阿里横评：https://www.faxai.cn/archives/6508
- 字节飞连 Agent 二面：https://developer.cloud.tencent.com/article/2673729
- AgentGuide：https://github.com/adongwanai/AgentGuide

### 工具、MCP 与 Skills

- 阿里云 Function Calling/MCP/Skills：https://developer.aliyun.com/article/1713530

### 可靠性与后端治理

- Agent 工具失败重试与回退：https://www.ai-master.cc/interview/agent-tool-error-001
- Agent 可观测性 Trace/Eval/Guardrail：https://ss-data.cc/posts/ss-1f72ef

## 搜索后形成的稳定趋势

### 1. 面试从框架名称转向工程细节

只说“用了 LangGraph、Milvus、MCP”已经不够。高频追问会继续落到：

- State 里有哪些字段。
- 工具 schema 如何定义。
- Observation 怎么回填。
- 死循环怎么阻断。
- 超时、重试、fallback 怎么分类。
- trace 和 eval 如何定位 bad case。

### 2. Workflow 与 Agent 的边界是必问题

面试官希望听到的不是“Agent 更智能”，而是：

- 硬规则、权限、状态收敛放 Workflow。
- 动态工具选择和不确定推理放 Agent。
- 不要用 LLM 代替普通 switch-case。

这与天宫项目当前“问诊 StateGraph + Knowledge ReAct”的结构吻合。

### 3. Tool Registry 比“工具很多”更有价值

高频考点包括：

- JSON Schema/Pydantic 双层校验。
- 角色和权限过滤。
- 高风险工具隔离。
- 超时、重试、幂等、fallback。
- 工具版本、发现和审计。

### 4. MCP/Skills 是协议理解题，不是堆名词题

需要讲清：

- Function Calling：模型到结构化调用。
- Tool Registry：应用内工具契约与治理。
- MCP：标准化暴露工具、资源、提示词。
- Skills：可复用指令、脚本和参考资料。
- A2A：Agent 间通信与能力发现方向。

当前项目只能写 MCP-style Tool Registry。

### 5. Memory 已从“存聊天记录”升级为 Context Engineering

高频追问包括：

- 短期状态、长期记忆和业务数据的边界。
- 写回守卫。
- 召回阈值。
- 时间衰减。
- 冲突更新和删除。
- 多用户隔离和身份安全。

### 6. RAG 评估和数据保鲜仍是核心

除了 Chunk、Embedding、Top-K、Rerank，面试已稳定追问：

- Golden Set 如何构造。
- Recall/Precision/Faithfulness 如何区分。
- 增量索引和知识保鲜。
- 空库、空命中和引用有效性。
- LLM-as-Judge 偏差。

天宫当前只有 fixture Benchmark 框架，不能写真实质量 baseline。

### 7. 后端能力仍是 Agent 岗底座

美团、字节飞连等面经仍会混合考察：

- Redis。
- 数据库与索引。
- 异步并发。
- 缓存一致性。
- 限流、熔断、降级。
- SSE/WebSocket。
- 算法题。

因此天宫简历第 5 条“Agent 后端治理”应该保留。

## 对当前简历的直接影响

推荐保留：

- Redis + StateGraph。
- Knowledge Tool Registry。
- Knowledge ReAct Runner。
- Redis + Chroma 跨会话记忆。
- fail-closed、trace、SQL 安全和稳定错误协议。

不要新增为已实现：

- 完整 MCP Server。
- Skills 运行时。
- A2A 或多 Agent 协商。
- BM25/RRF/Hybrid Retrieval。
- 真实 RAGAS 指标。
- 独立 Critic 在线强制链路。

## 资料可信度说明

中文面经和题库属于二手经验，不是公司官方题库。本文只把多个来源重复出现的主题作为趋势信号；技术事实仍以官方协议、框架文档和当前源码为准。搜索页面中出现的具体阈值、数据规模、面试公司归属和“标准答案”均不直接当作项目事实。
