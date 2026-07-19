# 简历版本

> 当前事实基线：2026-07-11。完成事项先看 [`10-completed-work-record-2026-07-11.md`](./10-completed-work-record-2026-07-11.md)，详细审计见 [`09-current-audit-and-improvement-plan.md`](./09-current-audit-and-improvement-plan.md)。

## 核心定位

当前最稳的项目标题：

> 天宫 AI · Agentic Workflow 与 Tool-Augmented RAG 后端系统

适合岗位：Agent 后端、AI 应用后端、Python 后端中的 Agent/RAG 方向。

不建议定位为“完全自主多智能体平台”。当前没有 Agent 间协议、协商和投票。仓库已有可构建的 React/Vite 最小患者问诊 Web，但仍是独立开发服务，没有统一生产部署和 Agent 诊断控制台，因此项目主体仍应定位为 Agent 后端。

准确的一句话定位：

> Workflow 负责确定性业务状态流转，Agentic 组件负责动态工具选择和知识检索，Tool Registry、trace/replay 与安全规则负责控制执行边界。

## 当前推荐版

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
   framework 兼容配置不得绕过证据与安全 Gate；按 JSON Action 执行 Thought -> Tool Call -> Observation，
   并以 max_steps、重复调用检测、未注册工具拒绝和失败 Observation 回填控制循环失控。

4. 实现 Redis 短期状态 + ChromaStore 跨会话记忆闭环：高置信且非强制结束的结论自动写回，
   下一会话按原始 user namespace 语义召回并以 score 阈值过滤；episodic 问诊记忆按 180 天
   指数半衰，semantic 长期事实不衰减，降低陈旧结论对当前诊断的干扰。

5. 补齐 Agent 后端治理：JSONL trace/replay 仅记录节点、工具枚举、耗时、状态、错误类型、
   重试、fallback 与证据计数，不保存患者原文、Thought、参数或 Observation；为 NL2SQL 增加
   SELECT-only、LIMIT、超时与 PII 拦截，并以自动化测试覆盖工具治理、ReAct、记忆和安全边界。
```

项目开始时间必须按真实经历调整。只确定当前仍在开发，所以旧文案的结束时间 `2026.05` 已改为“至今”。

## 10 行压缩版

```text
天宫 AI · Agentic Workflow 与 Tool-Augmented RAG 后端系统             2026.02 - 至今
技术栈：Python 3.11 / FastAPI / LangGraph / Chroma / Redis / PostgreSQL / Neo4j / DeepSeek
1. 设计 Redis 活跃问诊路由与 LangGraph 多轮工作流，以 9 个业务节点 + dispatcher、3 个动态入口保障问诊状态连续性。
2. 构建 MCP-style Tool Registry，将 5 类知识工具统一为带 schema、角色权限、超时、重试、fallback 的结构化契约。
3. 将可切换 ReAct Runner 接入 Knowledge Worker 主路径，默认 react、支持 framework 显式回滚，并控制循环失控。
4. 实现 Redis + ChromaStore 双层记忆闭环，支持高置信写回、跨会话召回、score 过滤和 180 天 episodic 半衰。
5. 建立 JSONL trace/replay 与 NL2SQL 安全网关，覆盖工具耗时、错误、重试、降级、SELECT-only、LIMIT 和 PII 拦截。
```

## ReAct 的安全说法

可以写：

```text
将自研 ReAct Tool Runner 接入 Supervisor 的 Knowledge Worker 主路径，默认 react，并保留 framework 显式回滚模式。
```

不能写：

```text
所有聊天请求都直接进入自研 ReAct Runner，且已经完成真实模型和全部中间件的生产压测。
```

当前 `/api/v1/chat` 仍先经过 Supervisor；只有被 Supervisor 路由到 Knowledge Worker 的请求默认进入自研 Runner。离线 API 集成测试已覆盖这条接线，但真实模型、Redis 和 Neo4j 场景仍有 3 项集成测试被跳过，不能写成“已完成生产压测”。

## Memory 的安全说法

可以写：

```text
实现 Redis 短期状态与 ChromaStore 跨会话记忆闭环；高置信结论写回后在下一会话按用户隔离召回，
episodic 记忆按日期衰减，semantic 事实不衰减。
```

不要写：

```text
长期记忆能永久、无误地提升诊断准确率。
```

闭环已经有代码和测试，但 `0.60` score 阈值、180 天半衰期仍是工程默认值，后续必须用 Benchmark 校准，不能声称已带来确定的准确率提升。

## 关于“多 Agent”的安全写法

可以写：

```text
采用 Supervisor / Worker 分层组织问诊、知识检索、报告、药物和运营能力；当前重点完成 Knowledge Agent 的工具治理。
```

不要写：

```text
多 Agent 自主协商
Agent-to-Agent 通信仲裁
A2A 协议落地
多 Agent 投票决策
所有 Worker 已复用统一 Tool Registry
```

`report_agent.py`、`drug_agent.py` 和 `operation_agent.py` 当前仍是 `tools = []`。

## AI 全栈边界

当前 `app/` 已是可构建的 React/Vite 最小患者问诊 Web，能调用 `/health` 和 `/api/v1/chat/stream`，并有前端测试、lint 和 production build 证据。但它仍是独立开发服务，尚未完成与 FastAPI 的统一生产部署，也没有 Agent 诊断控制台。投 AI 全栈时可以讲 SSE UI、错误态和接口契约，不能扩大成完整生产级 AI 全栈平台。

## 面试开场介绍

```text
这个项目我定位成 Agentic Workflow，而不是完全自由的 Autonomous Agent。医疗问诊需要可控状态流，
所以问诊链路用 LangGraph 保证确定性；知识侧把 DocRAG、GraphRAG、NL2SQL 和处方审核封装成
受权限、超时和降级控制的工具，并把可切换的自研 ReAct Runner 接入 Knowledge Worker。这样既保留
Supervisor 的职责，也能用 max_steps、重复调用检测、trace/replay 和 SQL 安全规则控制风险。当前最主要
的后续工作是把规则 Critic 扩展为离线/shadow 独立 Critic，并完成纯本地依赖和演示链路。
```

## 术语替换表

| 不建议写 | 建议写 |
| --- | --- |
| 医疗多智能体系统 | Agentic Workflow 与 Tool-Augmented RAG 后端系统 |
| 多 Agent 自主协商 | Supervisor / Worker 分层组织 |
| MCP 平台 | MCP-style Tool Registry |
| 全部聊天都直接走自研 ReAct | Supervisor 路由后，Knowledge Worker 默认走受控 ReAct 路径 |
| MilvusStore 双层记忆 | Redis 短期状态 + ChromaStore 跨会话召回与日期衰减 |
| RAGAS 指标提升 | 已有 fixture 评测框架，但当前无真实系统质量 baseline |
| 日志 | JSONL trace/replay 与工具调用审计 |

## 硬性红线

- 不写 RAGAS、Recall@K、Faithfulness 的真实结果；当前只有 fixture 评测框架，没有真实索引标签和系统 baseline。
- 不写 BM25、RRF、rerank 对照，当前没有实现。
- 不写 Memory 提升百分比，当前阈值和半衰期尚未经过 Benchmark 校准。
- 不写所有聊天都采用自研 Runner；当前只完成 Knowledge Worker 主路径接入。
- 不写所有 Worker 共用 Registry，当前主要落在 Knowledge Agent。
- 不写完整生产级 AI 全栈平台；当前只有最小患者 Web 开发服务。
- 不写任何没有结果文件和复现命令的提升百分比。
