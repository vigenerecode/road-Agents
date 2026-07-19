# 当前项目与简历复审计划

> 本文件是执行 ledger，不是产品事实源。当前能力、验证结果和唯一工作 ID 以 [`docs/CURRENT_STATUS.md`](docs/CURRENT_STATUS.md) 为准。

## 目标

基于 `docs/` 最新文档和当前代码，重新判断简历主张完成度、项目差异化与面试竞争力；使用 AnySearch 补充 2025-2026 大厂 Agent/RAG 面试题，最后输出按优先级排列的完善计划。

## 阶段

| 阶段 | 状态 | 产出 |
| --- | --- | --- |
| 1. 文档与代码现状盘点 | complete | 最新能力、测试、运行状态证据表 |
| 2. 简历逐条核验 | complete | 可写 / 降级措辞 / 不可写清单 |
| 3. AnySearch 面试题调研 | complete | 大厂高频问题与来源 |
| 4. 出彩度与差异化判断 | complete | 优势、同质化风险、面试追问风险 |
| 5. 完善计划与最终报告 | complete | `docs/resume-interview/09-current-audit-and-improvement-plan.md` |
| 6. P1 Memory 召回闭环 | complete | 写回守卫、跨会话召回、相似度过滤、日期衰减、+0.10 加权、全量回归 |
| 7. P2 ReAct 主路径接入 | complete | Feature Flag、统一入口、权限一致、非流式/SSE API 集成测试和回滚路径 |
| 8. P3 Benchmark MVP | complete | 12 条样例、离线确定性评分、JSON/Markdown fixture 报告，不接真实模型 |
| 10. P4 Evidence Critic MVP | complete | 规则型 finalize/retrieve_more/safe_fallback 决策与 ReAct trace |
| 11. P5 Hybrid Retrieval | deferred | 当前 Chroma 无真实索引和 relevance 标签，先退出主线 |
| 9. 2026-07-11 完成事项归档 | complete | P1/P2 总记录、验证结果、运行状态和残余风险 |
| 12. P4 独立 Critic Agent 方案 | complete | 双层 Critic 设计、研究依据、输入输出契约和失败策略 |
| 13. 纯本地 P6-P8 路线 | complete | 去 Milvus、本地运行加固、单链路演示闭环 |
| 14. 文档一致性复核 | complete | 当前文档索引、历史文档标记、链接和冲突扫描 |
| 15. 面向面试的 Agent 测试计划 | complete | 当前测试审计、外部评估方法、五点证据矩阵和实施计划 |
| 16. Agent 测试证据 Goal 执行 | in_progress | 路由/图契约、轨迹与 pass^k、30 条数据集、证据包和全量验收 |

## 判断原则

- 每条简历主张必须至少有代码路径、测试、演示命令、指标表或失败复盘中的一项证据。
- 网页内容只写入 `findings.md`，不直接作为代码事实。
- 不把计划中的能力当作已经实现。
- 优先级按“可运行性 > 可评估性 > 差异化 > 继续堆功能”排序。

## 当前问题

- `docs` 中存在多版路线图，需要区分旧结论和最新实现。
- 当前 Git 根目录可能在项目上层，不能依赖普通 `git diff` 判断本项目改动。
- 仓库存在已跟踪的 `简历话术.docx`；本轮事实核验主要读取 Markdown、源码和测试，不改写 DOCX。

## 最终结论

- 项目底层约 7/10，真实简历版本约 7.5/10；完成 Memory、主路径 ReAct 和 Benchmark 后可到 8-8.5/10。
- 最适合定位 Agent 后端 / AI 应用后端，不应定位完全自主多 Agent 或 AI 全栈。
- Memory 召回闭环、ReAct 主路径、Benchmark MVP 和规则型 Critic MVP 均已完成。
- P5 Hybrid Retrieval 延期；当前执行顺序不在本 ledger 复制，统一见 `docs/CURRENT_STATUS.md`。
- 项目保持纯本地，不建设 GitHub Actions；`app/` 作为已跟踪但未集成、未通过构建的独立资产保留，不纳入 P0.5 或 P6-P8 验收。

## P4 独立 Critic 与 P6-P8 文档任务

| 步骤 | 状态 | 验收 |
| --- | --- | --- |
| 1. 本地实现审计 | complete | 确认规则 Critic、LLM hallucination check、force_summary 和证据结构现状 |
| 2. 外部研究验证 | complete | 官方 Agent 工作流、Critic/self-correction、LLM-as-judge 和医疗评估资料完成交叉验证 |
| 3. 架构取舍确认 | complete | 用户确认双层方案：离线/shadow 为主，高风险在线拦截 |
| 4. P4 设计文档 | complete | 独立边界、EvidencePacket、结构化决策、限次循环、校准方案 |
| 5. P6-P8 路线文档 | complete | 纯本地、Python 3.11、Chroma only、无 Milvus/CI；不集成独立前端资产 |
| 6. 现有文档同步 | complete | 更新 01-11、实施日志、审计报告、README 和 improve-plan 跟踪文件 |
| 7. 文档验证 | complete | 当时的链接、代码块、占位词和 diff 检查通过；最新测试结果只维护在 `docs/CURRENT_STATUS.md` |

## P0.5 安全与事实基线阻断（2026-07-11）

本轮不复用历史“阶段”编号，使用唯一工作项 ID；生产代码一律先写失败测试并观察 RED。

| 工作项 | 状态 | 验收 |
| --- | --- | --- |
| P05-A 空证据与 max-step | complete | 空库/空命中不计成功证据；处方/Fusion/真实后端失败语义补齐；max-step 固定安全降级 |
| P05-B Chroma 就绪语义 | complete | Chroma 状态返回 `ready=false`、collection/record 数；只读搜索不创建缺失 collection |
| P05-C Hallucination/Fusion fail-closed | complete | Judge 字段严格校验；工具全空/全失败和 Fusion 未通过校验均不得输出确定性结论 |
| P05-D Drug Worker 阻断 | complete | 未接受控 Evidence 路径前，Supervisor 与模块级 Drug/legacy framework Agent 均不得模型裸答 |
| P05-E 稳定错误协议 | complete | REST、SSE、`/health/deps` 仅暴露稳定 `code/message/trace_id`，异常实例不能注入公开文案 |
| P05-F Trace/Log 脱敏 | complete | 不持久化 thought、患者原文、完整参数、直接标识；内部名称白名单、旧 replay 与 Uvicorn access log 覆盖 |
| P05-G 当前事实清单 | complete | 建立唯一 `CURRENT_STATUS`/evidence manifest；删除 GMV 串项目块；新文档不复用工作 ID |
| P05-H 全量验证与独立复核 | complete | `205 passed, 3 skipped`；compileall、泄漏扫描、diff check、真实 CLI/Uvicorn smoke、最终 review 均通过 |

### 本轮约束

- 保留现有 `README.md`、`app/`、`app.zip` 及根目录规划文件中的用户工作，不做无关改写。
- P0.5 只引入最小证据语义，不提前实现完整 P4 `EvidencePacket`。
- 不提交、不推送；除非用户另行明确授权。
- 医疗输出必须 fail-closed，患者内容、凭据、连接串和本地路径不得进入公开响应或持久化 trace/log。

## 2026-07-11 Git 工作区收敛与 P6-P8 交接

用户已明确授权提交当前全部工作区内容；本节覆盖上方 P0.5 的临时“不提交”约束，但不授权 push。

| 步骤 | 状态 | 验收 |
| --- | --- | --- |
| 1. 工作区与大文件审计 | complete | 已核对 tracked/untracked/ignored 文件、历史提交风格及秘密/临时产物风险 |
| 2. 提交前验证 | complete | 后端全量/compileall/pip check 通过；前端 build/lint 已实跑并如实记录既有失败 |
| 3. 分组提交 | complete | `5a5239e` 后端安全基线、`c1f29bb` 前端原始资产、`feba827` 文档 ledger |
| 4. 清洁检查 | complete | `feba827` 后 `git status --short` 无输出；未 push |
| 5. P6-P8 goal 交接 | complete | 已基于提交后的干净基线准备可复制 `/goal` 指令 |

## P1 Memory 执行拆解

| 步骤 | 状态 | 验收 |
| --- | --- | --- |
| 1. 基线与计划复核 | complete | `.venv` 下现有 Memory 测试 `2 passed`，确认 Task 3 历史提交不存在 |
| 2. 写回负向分支测试 | complete | 低置信、强制结束、匿名、Store 异常均有回归测试 |
| 3. 召回主路径 TDD | complete | 会话 A 写回后，会话 B 在同一原始 user namespace 召回 |
| 4. 召回质量与降级 | complete | 最低相似度、空查询、跨用户隔离、Store 异常、合并去重 |
| 5. 日期衰减 | complete | episodic 记忆 180 天指数半衰，semantic 记忆不衰减，取最大有效 bonus |
| 6. 加权与全量验证 | complete | 新记忆 `0.50 -> 0.60`，180 天 `0.55`，专项 21 项、全量 68 项通过 |
| 7. 文档同步 | complete | 实现日志、Memory 进度和简历事实状态一致 |

## P2 ReAct 主路径执行拆解

| 步骤 | 状态 | 验收 |
| --- | --- | --- |
| 1. 设计与代码路径复核 | complete | 切换点确定为 Supervisor 已注册的 `call_knowledge_agent` |
| 2. 配置与统一执行入口 | complete | react/framework 可控切换，默认 react |
| 3. ToolRuntime 上下文接线 | complete | user/session/role 传递且 runtime 不暴露给模型 |
| 4. 两模式权限一致 | complete | patient 在 framework/react 均看不到 SQL/处方 |
| 5. API 集成测试 | complete | 非流式 chat 和 SSE 均验证默认 patient context |
| 6. Trace 与全量回归 | complete | runner_start trace、compileall、80 passed/3 skipped、Uvicorn 烟测 |

## 2026-07-11 P6-P8 连续实施 Goal

> 本节仅记录执行状态；能力事实与最新实测仍以 `docs/CURRENT_STATUS.md` 为准。阶段严格按用户指定顺序推进，并在每阶段完成 focused/P0.5 验证、独立审查和本地提交后更新。

| 工作项 | 状态 | 完成定义 |
| --- | --- | --- |
| 基线恢复 | complete | `feat/memory-loop`、HEAD `c52de31`、干净工作区；完整读取指定事实源并完成当前源码/环境审计 |
| P6-CORE | complete | Chroma 唯一运行时向量后端、可逆数据保留迁移、依赖/Compose/setup 收敛、全新 Python 3.11 venv 验证；提交 `58799de`..`e7c486f`，review Critical/Important 0 |
| P4-AB | in_progress | EvidencePacket 全链路与唯一确定性 Evidence/Safety Gate，覆盖全部终止/失败/权限分支 |
| P7-CORE | pending | minimal/standard 模式、有界依赖探测、稳定 health 契约、可移植 PowerShell 生命周期与真实 smoke |
| P4-C | pending | 独立结构化 Critic、一次补检索闭环、offline/shadow 校准与版本化指标报告 |
| P8-DEMO | pending | 四类 deterministic 药物安全案例真实执行生产 Runner/Gate/Critic/trace/Benchmark/report |
| 最终验收 | pending | 全新 venv、全量 pytest/compileall/pip check、迁移往返、Compose、双模式 smoke、隐私/allowlist/manifest/diff 检查与最终 reviewer |

### 本 Goal 不变量

- 不修改或集成 `app/`、`app.zip`；不读取、删除或重写历史私有 trace/log/data。
- 不建设 GitHub Actions、远程 CI、P5、第二向量库、多 Judge 或无限反思。
- 所有行为变更执行 TDD RED→GREEN；旧计划中的固定 revision、硬编码 Python 路径和过期细节必须由当前源码与实测替换。
- 允许本地提交但不 push/PR/发布；结束时 `git status` 必须干净。

## 2026-07-11 前端展示能力规划

| 步骤 | 状态 | 验收 |
| --- | --- | --- |
| 1. 公开接口与内部能力盘点 | complete | HTTP 路由、健康、Trace、Replay、Benchmark、Critic、反馈能力均以源码确认 |
| 2. 展示分层与边界设计 | complete | 用户选择 C：独立面试演示/开发诊断控制台，患者主界面保持隔离 |
| 3. 方案比较与用户确认 | complete | 用户明确选择“主要做面试演示控制台” |
| 4. 设计与实施计划 | complete | 已写正式 spec、逐任务实施计划、app 落地文档和可复制 `/goal` 指令；未修改生产代码 |
| 5. 文档事实与自检 | complete | README/CURRENT_STATUS/规划 ledger 已同步；核心文档存在、无未决占位词，diff check 仅有既有行尾提示 |

## 2026-07-12 面向面试的 Agent 测试规划

| 步骤 | 状态 | 验收 |
| --- | --- | --- |
| 1. 当前事实与测试资产审计 | complete | 已核对 `CURRENT_STATUS`、专项 spec/plan、测试、evals、脚本和近期 Critic 提交 |
| 2. Exa 与 AnySearch 外部研究 | complete | 已覆盖 trajectory eval、trace grading、代码/模型/人工 grader、pass^k、RAG 与 MCP 安全 |
| 3. 简历五点证据与缺口矩阵 | complete | 已识别问诊路由/图拓扑、live baseline、重复运行和统一证据索引为主要缺口 |
| 4. 新建详细测试计划 | complete | 已创建 `docs/resume-interview/18-interview-oriented-agent-testing-plan.md` 并更新索引 |
| 5. 文档与链接验证 | complete | 已验证既有证据路径、代码围栏、占位词、尾随空格、换行和 diff check |

## 2026-07-12 P6-P8 Goal 最终收口

> 本节覆盖“P4-AB in_progress、P7/P4-C/P8 pending”的旧执行状态；提交与实测证据见 `docs/CURRENT_STATUS.md`。

| 工作项 | 状态 | 实际验收 |
| --- | --- | --- |
| P6-CORE | complete | `58799de..e7c486f`；Chroma-only、可逆迁移、全新 Python 3.11、Compose/profile 与 reviewer 通过 |
| P4-AB | complete | `cca7d35..714ee87`；结构化 EvidencePacket、唯一 Gate、权限/SQL/引用/冲突/终止路径 fail-closed |
| P7-CORE | complete | `8230e7f`；minimal/standard、有界依赖健康、项目级 PowerShell 生命周期与真实双模式 smoke |
| P4-C | complete | `00bc81b..b13b539`；独立 Critic、一次补检索闭环、offline/shadow 指标；`enforcement_eligible=false` |
| P8-DEMO | complete | `3d4259e`；四案例真实生产链路、脱敏 trace、Benchmark/report 与 live 安全退出契约 |
| 最终验收 | complete | fresh venv `1034 passed, 6 skipped`；Alembic 往返、Compose 三配置、minimal/standard、P8 4/4、扫描/manifest/diff 均通过 |
| 最终独立 reviewer | in_progress | 文档提交后审查 `c52de31..HEAD`；Critical/Important 必须为 0 |

范围限制保持不变：不集成 `app/**`，不建设 CI/P5/第二向量库/多 Judge/P4-D，不读取或改写历史私有 trace/log/data，不 push/PR/发布。

## 2026-07-12 `15d439b` 补充收口

| 工作项 | 状态 | 实际验收 |
| --- | --- | --- |
| P4-AB claim 绑定加固 | complete | 非低风险 answer 严格确定性渲染；Graph/SQL claim 不提权；focused `444 passed, 1 skipped` |
| P8 v2 版本化 | complete | 删除运行时 dataset patch；v2 dataset/manifest/fixture 直接驱动 Runner/Gate/Critic/Benchmark，4/4 |
| fresh 全量验收 | complete | Python 3.11.9；`1001 passed, 4 skipped`；verify、Alembic 往返、Compose、双模式 smoke、扫描均通过 |
| 最终独立 reviewer | pending | reviewer 平台请求被 429 中断；必须取得 Critical=0、Important=0 后才能完成 Goal |

最终代码验证目标为 `15d439bccb2c6bdf8b30e5a62ffe46cd9198cd3b`；共享工作区外部修改不属于本 Goal，也不得为追求全局 clean 而回滚或误提交。

## 2026-07-12 P6-P8 主线程最终审计

> 本节覆盖上文 reviewer pending 和旧验证目标；按用户最新指令不再使用子 agent。

| 工作项 | 状态 | 实际验收 |
| --- | --- | --- |
| 原始答案 Gate 绑定 | complete | `96a36d4`；Runner 级普通空格、尾随换行、NBSP 先 RED 后 GREEN |
| 工具异常文本脱敏 | complete | `dd0aa8c`；共享 ToolResult 只保留异常类型和固定文案，安全回归 `177 passed` |
| 主线程最终复审 | complete | 逐项核对 P6/P4-AB/P7/P4-C/P8/P0.5；修复后 Critical=0、Important=0 |
| final fresh 验收 | complete | Python 3.11.9；`1004 passed, 4 skipped`；verify、final-head Alembic、双模式 smoke、P8、扫描和资源清理通过 |
| 文档与提交 | complete | 精确暂存本节和另外三份指定文档的新收口区块，不包含共享外部修改 |

最终代码验证目标为 `dd0aa8c`；不 push、PR 或发布，`app/**` 和其他并行任务仍不属于本 Goal。
