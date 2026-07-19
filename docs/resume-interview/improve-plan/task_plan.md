# Agentic 改造任务计划（历史镜像）

> 本文件不再维护当前状态。唯一事实源见 [`../../CURRENT_STATUS.md`](../../CURRENT_STATUS.md)。

> 当前状态：2026-07-11 同步版。早期 P0-P7 编号已被后续实现和本地路线替代。

## 目标

把 `tiangong-agent` 保持为一个可控、可评估、可在低配置机器本地运行的 Agentic Workflow 后端项目。

当前真实主线：

1. Redis 会话状态 + StateGraph 多轮工作流。
2. Knowledge 路径的 MCP-style Tool Registry。
3. 受控 ReAct Tool Runner。
4. Redis Checkpointer + ChromaStore 双层记忆。
5. Trace、SQL/角色权限、超时、失败降级和证据治理。

## 已完成

| 阶段 | 状态 | 证据 |
| --- | --- | --- |
| Agentic 底座 | complete | Tool Registry、Tool Executor、Trace/Replay、ReAct Runner |
| Memory 闭环 | complete | 写回、跨会话召回、score 过滤、日期衰减 |
| ReAct 主路径 | complete | `742ca56`，默认 react、framework 回滚 |
| Benchmark MVP | complete | 12 条 fixture、确定性指标、JSON/Markdown 报告 |
| 规则型 Evidence Critic | complete | `cc47f54`，finalize/retrieve_more/safe_fallback |

该测试数字仅是历史阶段快照，最新验证结果见 `CURRENT_STATUS.md`。

## 当前执行路线

| 阶段 | 状态 | 产出 |
| --- | --- | --- |
| P4 独立 Critic | design_complete | EvidencePacket、双层 Gate、shadow、高风险强制设计 |
| P5 Hybrid Retrieval | deferred | 等待真实 Chroma 索引和 relevance 标签 |
| P6 本地依赖收敛 | planned | Python 3.11、Chroma only、彻底删除 Milvus |
| P7 本地运行加固 | planned | minimal/standard 模式、健康检查、PowerShell 脚本 |
| P8 药物安全演示 | planned | 四类 fixture 案例、trace、JSON/Markdown 报告 |

## 已确认决策

- 项目纯本地维护，不上传 GitHub。
- 不建设 GitHub Actions。
- 不补前端。
- 不做多 Agent 自主协商、A2A 或完整 MCP Server。
- Milvus、pymilvus、etcd 和 Attu 从当前架构彻底退出。
- Chroma 是唯一向量后端。
- 独立 Critic 先离线/shadow，只对高风险医疗回答在线强制。
- Critic 不直接改写答案，最多评价一次、补检索一次。
- P5 在没有真实检索标签前不恢复。

## 当前文档

- `docs/superpowers/specs/2026-07-11-independent-critic-agent-design.md`
- `docs/superpowers/plans/2026-07-11-independent-critic-agent.md`
- `docs/superpowers/plans/2026-07-11-local-p6-p8.md`
- `docs/resume-interview/11-local-p6-p8-roadmap.md`

## 下一代码步骤

从 P4-A 开始：

1. 增加 `EvidencePacket/CriticRequest/CriticDecision`。
2. 让 ToolResult 携带结构化证据。
3. 统一规则 Critic 与 hallucination check。
4. 接入离线/shadow Critic。
5. 完成后进入 P6 去 Milvus。
