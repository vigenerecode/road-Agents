# Agentic 改造进度（历史镜像）

> 本文件保留历史过程，不再维护当前测试数和执行阶段。唯一事实源见 [`../../CURRENT_STATUS.md`](../../CURRENT_STATUS.md)。

## 历史完成项

- 2026-07-06：建立初始 Agentic 改造计划。
- 2026-07-09：默认向量后端迁移为 Chroma，Python 基线改为 3.11。
- 2026-07-10：Memory 召回闭环完成，commit `8ece187`。
- 2026-07-10：Knowledge Worker ReAct 主路径完成，commit `742ca56`。
- 2026-07-11：Benchmark MVP 完成，最终 commit `515a63d`。
- 2026-07-11：规则型 Evidence Critic MVP 完成，commit `cc47f54`。
- 当时测试基线为 `125 passed, 3 skipped, 1 warning`，仅作历史记录。

## 2026-07-11 路线重排

- 用户确认项目保持纯本地，不上传 GitHub。
- 用户确认不建设 GitHub Actions，不补前端。
- 用户确认彻底排除 Milvus，不再保留可选 profile。
- 搜索并验证独立 Critic 架构：Anthropic、LangGraph、CRITIC、自我纠错局限、LLM-as-judge 偏差和医疗 Judge 研究。
- 本地审计发现规则 Critic 只看计数；`hallucination_check.py` 未测试且异常 fail-open。
- 用户确认双层 Critic：规则 Gate 常驻，独立 Critic 离线/shadow 优先，高风险在线强制。
- P5 Hybrid Retrieval 延期。
- P6 改为本地依赖收敛和彻底去 Milvus。
- P7 改为本地运行加固和 PowerShell 操作脚本。
- P8 改为药物安全单链路 fixture/live 演示。

## 已新增文档

- `docs/superpowers/specs/2026-07-11-independent-critic-agent-design.md`
- `docs/superpowers/plans/2026-07-11-independent-critic-agent.md`
- `docs/superpowers/plans/2026-07-11-local-p6-p8.md`
- `docs/resume-interview/11-local-p6-p8-roadmap.md`

## 已同步文档

- `docs/resume-interview/README.md`
- `docs/resume-interview/02-big-tech-interview-playbook.md`
- `docs/resume-interview/03-project-story-bank.md`
- `docs/resume-interview/04-risk-map-and-roadmap.md`
- `docs/resume-interview/05-question-bank.md`
- `docs/resume-interview/06-one-page-cheatsheet.md`
- `docs/resume-interview/07-agentic-improvement-plan.md`
- `docs/resume-interview/08-implementation-log.md`
- `docs/resume-interview/09-current-audit-and-improvement-plan.md`
- `docs/resume-interview/10-completed-work-record-2026-07-11.md`
- `docs/resume-audit-and-plan.md`
- `docs/chroma-migration-and-runbook-2026-07-09.md`

## 下一代码阶段

按 `docs/superpowers/plans/2026-07-11-independent-critic-agent.md` 从契约测试开始执行 P4。P4 的离线/shadow 基础完成后，按 `docs/superpowers/plans/2026-07-11-local-p6-p8.md` 执行 P6-P8。
