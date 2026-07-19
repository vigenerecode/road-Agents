# 简历与面试文档包

本目录用于整理 `tiangong-agent` 项目的简历和面试材料，当前优先服务 Agent 后端、AI 应用后端和 Python 后端中的 Agent/RAG 方向。

> **唯一当前事实基线：** [`../CURRENT_STATUS.md`](../CURRENT_STATUS.md)。本目录其余文件是简历材料、历史审计、实施记录或路线设计，不再各自维护“最新测试数”和“当前阶段”。
>
> **架构与执行状态：** 统一见 [`../CURRENT_STATUS.md`](../CURRENT_STATUS.md)。本索引不再复制当前路线、测试数或验收状态。

当前最稳的项目定位是：

> 天宫 AI 不是强自主 Autonomous Agent，而是一个面向医疗问诊场景的 Agentic Workflow 与 Tool-Augmented RAG 系统。

这句话比“医疗多智能体问诊系统”更适合大厂面试。它承认项目以确定性流程为主，同时把亮点落在状态流、工具注册、ReAct 工具调用、记忆、后端治理和可观测性上。

## 文档索引

| 文件 | 用途 |
| --- | --- |
| `01-resume-versions.md` | 简历写法草案与风险措辞；事实仍需回查 manifest。 |
| `02-big-tech-interview-playbook.md` | 字节、腾讯、阿里风格的 Agent/RAG 面试追问手册。 |
| `03-project-story-bank.md` | 项目故事库、STAR 讲法、架构图和可复用回答。 |
| `04-risk-map-and-roadmap.md` | 历史风险地图；当前状态以 `../CURRENT_STATUS.md` 为准。 |
| `05-question-bank.md` | Agent、Workflow、RAG、MCP、Memory、Eval、安全高频问答。 |
| `06-one-page-cheatsheet.md` | 面试前一页速记。 |
| `07-agentic-improvement-plan.md` | 2026-07-06 的历史初始方案；当前路线已被 11 替代。 |
| `08-implementation-log.md` | 已落地代码、测试、提交和限制的实施日志。 |
| `09-current-audit-and-improvement-plan.md` | 2026-07-10/11 历史源码审计与简历判断。 |
| `10-completed-work-record-2026-07-11.md` | P1/P2 完成过程及后续 P3/P4 状态补充。 |
| `11-local-p6-p8-roadmap.md` | 纯本地 P6-P8 路线设计输入，执行顺序以 manifest 为准。 |
| `12-2026-chinese-agent-interview-question-list.md` | 285 道中文 Agent/RAG/后端/AI 全栈题单。 |
| `13-resume-five-points-deep-dive.md` | 简历五点逐条拷打、回答、代码证据和边界。 |
| `14-project-introduction-and-mock-interview.md` | 15 秒到 3 分钟项目介绍、分厂模拟面试和反问。 |
| `15-research-sources-and-interview-trends.md` | Exa、AnySearch、Chrome 检索来源和趋势总结。 |
| `16-high-frequency-theory-answers.md` | 60 道 Agent/RAG/Memory/Eval/后端理论题标准答案。 |
| `17-agent-system-design-answer-templates.md` | 10 类大厂 Agent 系统设计题答题模板。 |
| `18-interview-oriented-agent-testing-plan.md` | 面向简历五点的 Agent 测试、评测、故障注入和面试证据落地计划。 |
| `19-agent-testing-goal-command.md` | 可复制的 Agent 测试增强 `/goal` 指令、专项与完整验收命令。 |
| `improve-plan/` | 历史中文进度镜像，不维护当前完成状态。 |

独立 Critic 的设计与实施计划位于：

- [`../superpowers/specs/2026-07-11-independent-critic-agent-design.md`](../superpowers/specs/2026-07-11-independent-critic-agent-design.md)
- [`../superpowers/plans/2026-07-11-independent-critic-agent.md`](../superpowers/plans/2026-07-11-independent-critic-agent.md)
- [`../superpowers/plans/2026-07-11-local-p6-p8.md`](../superpowers/plans/2026-07-11-local-p6-p8.md)

## 当前推荐简历主线

最终建议压缩为 5 条：

1. Redis 会话标记 + StateGraph 多轮工作流。
2. Knowledge Agent 内 5 类工具的 MCP-style Tool Registry。
3. Knowledge Agent 中的 ReAct Tool Runner。
4. Redis 短期状态 + ChromaStore 高置信写回、跨会话召回与日期衰减。
5. Agent 后端治理：超时、异常隔离、失败降级、trace/replay、SQL 安全网关。

其中第 2 条不要写成“多 Agent 自主协商”。当前更安全的表达是：

> 在 Knowledge Agent 中构建 MCP-style Tool Registry，统一 5 类知识工具的 schema、角色权限、超时、重试和降级。

不要扩大成“所有 Worker 已复用”，因为 report/drug/operation Worker 当前仍是空工具列表。

## 面试定位回答

当面试官问“这到底是不是 Agent 项目”时，推荐回答：

> 严格讲，它不是完全自由的 Autonomous Agent，而是一个可控 Agentic Workflow。医疗问诊需要确定性和安全边界，所以我把问诊主链路放在 StateGraph 里保证状态收敛；聊天先由 Supervisor 路由，Knowledge Worker 默认进入受 Tool Registry 约束的自研 ReAct Runner。当前未提交 P0.5 工作区中，framework 兼容值只做 fail-closed，不再作为模型回答回滚路径；最终验收以 manifest 为准。

## 后续执行原则

后续仅按 [`../CURRENT_STATUS.md`](../CURRENT_STATUS.md) 的唯一工作 ID、执行顺序和验收口径推进。

## 参考来源

- https://cloud.tencent.com/developer/article/2668240
- https://developer.aliyun.com/article/1739618
- https://notes.kamacoder.com/interview/llm/20260506bytedance.html
- https://notes.kamacoder.com/interview/llm/agent_interview.html
- https://github.com/adongwanai/AgentGuide
- https://www.faxai.cn/archives/6508
