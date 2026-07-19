# CURRENT_STATUS — tiangong-agent

> 唯一当前事实源。更新日期：2026-07-12；分支：`feat/memory-loop`。
>
> `docs/` 下其他审计、路线、故事库和实施记录均是历史输入或专项说明；若与本文件冲突，以本文件和当前源码/测试为准。

## 当前结论

项目当前定位是医疗 Agentic Workflow 与受控 Tool-Augmented RAG 后端，不是完全自主多 Agent，也不是已完成临床验证的医疗系统。

版本与资产边界：P0.5 后端安全基线已提交为 `5a5239e`；React/Vite 原始资产曾以 `c1f29bb` 引入，随后工作区已将 `app/` 收敛为最小患者问诊 Web。2026-07-12 已完成默认关闭的 `/demo` Agent 演示诊断控制台及 6 个薄只读 Demo GET API，并通过前后端自动化、真实启动与浏览器验收。它仍是独立 Web 开发与本地演示服务，不代表完整患者端、生产部署、临床验证或 AI 全栈能力。仓库存在已跟踪的 `简历话术.docx`，事实审查仍以 Markdown、源码和测试为主。

### Agent 演示诊断控制台（工作区已实现）

- 后端只有 `ENABLE_DEMO_API=true` 时才注册 `/api/v1/demo/*`；默认 OpenAPI 无 Demo 路由。开启后精确提供 capabilities、status、Trace 列表/详情、Benchmark 列表/详情 6 个只读 GET。
- 前端只有 `VITE_ENABLE_DEMO_UI=true` 时才注册 `/demo`；页面和 Service 独立 lazy load。关闭时 `/demo` 进入全局 404，不是仅隐藏导航。
- Trace/Benchmark 只返回脱敏 allowlist 工程字段；Demo API/UI 默认关闭，即使开启也只适合可信本地或受控开发环境，不应直接暴露公网。
- `/demo/live` 固定为 `not_exposed`。当前 Chat API 的客户端身份不是认证，也没有安全隔离的匿名 Demo Session，因此控制台不发送 Chat 请求。
- Benchmark `mvp-fixture` 只用于验证评测链路，不代表生产模型、医疗正确性或系统质量；当前报告没有聚合 failure 指标，前端不自行猜算。
- `/demo/health` 复用真实依赖检查；本地多个依赖不可用时约需 40–50 秒。`ok=true, ready=false` 明确显示为“服务可用、证据未就绪”。
- 浏览器 Trace 验收使用 `.vite/demo-runtime` 中的脱敏契约 fixture，不是真实模型 Trace；未虚构 Live Trace 关联。
- 验证：后端 Demo focused 57 passed/2 skipped；最终后端全量 752 passed/5 skipped/1 warning；前端 16 files/95 tests、ESLint、Vite build 通过；Python compileall 通过。
- 并发工作区说明：验证期间独立 Critic/ReAct 改动曾短暂造成一个非 Demo 测试冲突，本任务未越界修改 Agent 主链路。该任务收敛后已重跑全量，原失败用例与全部仓库测试均通过。

P0.5 安全与事实基线已完成实现、验收和提交。第一轮实现后的 Judge、处方、framework/Drug、错误目录、legacy replay 和真实 Uvicorn access log 缺口均已按 TDD 修复；最终独立 reviewer 对该后端基线给出 `READY`，Critical/Important 代码问题为 0。

P6-CORE 已完成实现、真实 PostgreSQL 数据保留迁移、全新 Python 3.11 环境验证和独立审查。Chroma 现为唯一运行时向量后端；默认 Compose 仅包含 PostgreSQL/Redis，`files`/`graph` profile 分别增加 MinIO/Neo4j；`Consultation.vector_doc_id` 由实际旧 Alembic head `56b80cf07752` 的后继 revision `8b4e1f7ca2d9` 可逆迁移。P6 代码提交范围为 `58799de` 至 `e7c486f`，task reviewer 最终 Critical 0、Important 0。

下列条目描述当前已提交后端基线；逐项验收状态以 Evidence manifest 为准：

- Doc/Graph/Multi 检索使用显式 `evidence_count`；空库和空命中不再因非空状态文案被计为证据。
- Chroma heartbeat 与 evidence readiness 分离；`/health/deps` 返回 `ready`、collection 数和 record 数。
- hallucination checker 异常和非法 JSON 均 fail-closed；未通过校验的 Fusion 草稿不会返回用户。
- ReAct max-step 不再调用模型执行无门禁 `force_summary`。
- model-only Drug Worker 暂停，只返回固定安全说明。
- REST、SSE 和依赖健康错误仅暴露稳定 `code/message/trace_id`。
- trace v2 不保存 raw user/session ID、thought、arguments、observation、答案或异常 message。
- 生产源码禁止 `print()`；日志调用受 AST 门禁约束，不直接引用患者字段或原始异常对象。

## Evidence manifest

| 声明 | 状态 | 代码证据 | 测试证据 | 限制 |
| --- | --- | --- | --- | --- |
| StateGraph 多轮问诊 | 已实现 | `src/agents/inquiry/graph.py` | `test/test_memory_loop.py` | 当前没有独立拓扑测试；医疗决策支持，不替代医生 |
| Memory 写回、跨会话召回和日期衰减 | 已实现 | `src/agents/inquiry/graph.py`、`src/agents/inquiry/confidence.py` | `test/test_memory_loop.py` | 阈值和半衰期仍是工程默认值 |
| Knowledge ReAct 主路径 | 已实现 | `src/agents/workers/knowledge_agent.py`、`src/agents/knowledge/react_runner.py` | `test/test_knowledge_routing.py`、`test/test_react_runner.py` | 仅限 Knowledge Worker；P0.5 下 framework 兼容模式必须 fail-closed |
| Tool Registry 治理 | 已实现于 Knowledge 路径 | `src/agents/knowledge/tool_specs.py`、`src/agents/knowledge/tool_executor.py`、`src/agents/knowledge/tool_registry.py` | `test/test_tool_registry.py`、`test/test_tool_role_filter.py` | 不是 MCP Server；其他 Worker 未统一复用 |
| 空证据 fail-closed | P0.5 已验收 | `src/agents/knowledge/tool_specs.py`、`src/agents/knowledge/doc_rag.py`、`src/agents/knowledge/graph_rag.py`、`src/agents/knowledge/fusion.py`、`src/agents/knowledge/prescription_review.py`、`src/agents/knowledge/react_runner.py` | `test/test_doc_rag_evidence.py`、`test/test_evidence_critic.py`、`test/test_react_runner.py`、`test/test_p0_stability.py` | 仅显式 `evidence_count>0` 可放行；不是完整 EvidencePacket |
| Chroma readiness/count | P0.5 已实现 | `src/infra/vector_store.py`、`src/main.py` | `test/test_vector_store.py`、`test/test_app_routes.py` | 当前本地 `knowledge_docs` 可能缺失或为空，届时 `ready=false` |
| Chroma-only 本地运行时与可逆字段迁移 | P6 已验收 | `src/infra/vector_store.py`、`docker-compose.yml`、`src/modules/medical/model.py`、`alembic/versions/8b4e1f7ca2d9_rename_consultation_vector_document_id.py` | `test/test_local_runtime_config.py`、`test/test_vector_document_id_migration.py` | 历史初始 migration 和 downgrade 必须保留 Milvus 字段名；不代表 P7 运行模式/health 已完成 |
| Hallucination/Fusion fail-closed | P0.5 已验收 | `src/agents/knowledge/hallucination_check.py`、`src/agents/knowledge/fusion.py` | `test/test_hallucination_check.py` | Judge 字段、类型、范围、unsupported claims 均严格校验；未实现独立 Judge 校准 |
| Drug/legacy framework 安全阻断 | P0.5 已验收 | `src/agents/tools/worker_tools.py`、`src/agents/workers/drug_agent.py`、`src/agents/workers/knowledge_agent.py` | `test/test_drug_agent_safety.py`、`test/test_knowledge_routing.py` | Supervisor、mode、create/get 直达入口均阻断；具体用药能力当前不可用 |
| 稳定公开错误协议 | P0.5 已验收 | `src/core/error_response.py`、`src/core/exceptions.py`、`src/api/routers/chat.py`、`src/main.py` | `test/test_api_error_safety.py` | 异常实例不能注入公开 code/message；SSE 错误事件 HTTP 状态仍为 200 |
| Trace/log 脱敏 | P0.5 已验收 | `src/agents/knowledge/trace_types.py`、`src/infra/agent_trace.py`、`src/agents/knowledge/feedback.py`、`src/middlewares/logging.py`、`src/core/logger.py`、`scripts/replay_trace.py` | `test/test_agent_trace.py`、`test/test_log_redaction.py` | legacy replay 只读净化；不读取、删除或改写既有私有输出；Uvicorn access log 默认关闭 |
| Benchmark MVP | 已实现 fixture 框架 | `src/evaluation/models.py`、`src/evaluation/metrics.py`、`src/evaluation/runner.py`、`src/evaluation/report.py`、`evals/` | `test/test_benchmark_models.py`、`test/test_benchmark_metrics.py`、`test/test_benchmark_runner.py` | fixture 不是生产系统质量 baseline |
| 独立 Critic Agent | 仅设计 | `docs/superpowers/specs/2026-07-11-independent-critic-agent-design.md` | 无生产验收 | 未接在线链路，不能写成已实现 |
| Hybrid Retrieval | 延期 | 路线文档 | 无 | 当前缺真实 knowledge collection 与 relevance 标签 |

## 当前健康语义

- `GET /health`：仅表示 API 进程存活。
- `GET /health/deps`：返回依赖状态和同一 request trace ID。
- Chroma `ok=true`：heartbeat 可用。
- Chroma `ready=true`：所有要求的 evidence collection 均存在且记录数大于 0。
- `ready=false`：系统不得把空库或空命中包装成有证据回答。

## 当前安全边界

- Public chat 角色固定为 patient。
- Drug Worker 暂停模型调用。
- patient 不可见 NL2SQL 和处方审核工具。
- 工具全失败、显式全空、hallucination checker 失败和 max-step 均必须进入固定安全响应。
- P0.5 下 framework 兼容模式不得绕过 ReAct evidence/safety gate。
- direct final 且从未调用工具的通用风险分类尚未在 P0.5 封死，留给 `P4-AB` 的确定性 Gate。
- trace/log 只用于运行元数据，不再作为患者内容或模型思维存储。

## 当前限制

- 公开 Chat API 的 `user_id`/`patient_id` 目前由客户端提交，不构成认证或授权；它可能参与患者上下文、长期记忆和问诊状态访问。当前仅适合可信本地开发，不应将匿名前端 ID 描述为安全身份隔离；已实现的 `/demo/live` 因此固定为 `not_exposed` 且不发送 Chat。
- 不声称真实 LLM、PostgreSQL、Redis、Neo4j、MinIO 的生产集成已通过本轮验证。
- P6 已在独立临时 Python 3.11.9 venv 从 34 个固定直接依赖完成重建；仓库旧 `.venv` 的已安装集合仍不是验收事实源。
- Chroma 当前是否 evidence-ready 以 `/health/deps` 实测为准，不能用 heartbeat 代替。
- 完整 EvidencePacket、claim-to-source、引用有效性、来源冲突和独立 Critic 尚未实现。
- 旧 JSONL trace 和 30 天日志可能含历史明文；未经用户授权，本轮不删除或重写历史文件。
- `app/` 当前是可构建的独立患者问诊 Web 开发服务，并已实现默认关闭的 Agent 演示诊断控制台，但尚未形成与 FastAPI 同进程部署的生产集成。不建设 GitHub Actions，保持纯本地工作流。
- P0.5 关键新增模块和安全测试已显式包含在 `5a5239e`，不再存在 tracked 源码依赖 untracked 模块的交付风险。

## 下一执行顺序

使用唯一工作 ID，不再在多份文档复用通用顺序编号：

```text
P05-H：已完成并提交（`5a5239e`）
-> P6-CORE：已完成并提交（`58799de`..`e7c486f`）
-> P4-AB：当前执行项；EvidencePacket、角色接线、确定性 Gate
-> P7-CORE：运行模式、启动超时、本地脚本
-> P4-C：离线/shadow 校准
-> P8-DEMO：使用真实生产组件的药物安全演示
```

## 验证记录

- 提交前 fresh 全量离线回归：`.venv\Scripts\python.exe -m pytest -q` → `205 passed, 3 skipped, 1 warning in 6.21s`。
- 合并安全专项：Judge、处方、Registry/Runner、Drug/framework、API/health、trace/replay、log → `113 passed, 1 warning`。
- `.venv\Scripts\python.exe -m compileall -q src scripts`：通过。
- Python 源码泄漏扫描：无 traceback formatter、raw payload 模板、`logger.exception` 等命中；AST 日志门禁通过。
- 文档污染关键词扫描：`CURRENT_STATUS`、故事库和索引均无命中。
- Manifest 校验：45 个 evidence 路径全部存在；canonical work ID 齐全，无 `NEXT-*`/复用 ID。
- `git diff --check`：通过；仅有 Windows LF/CRLF 转换提示。
- Chroma 本地实测：`ok=true`、`ready=false`、`collection_count=0`、`record_count=0`、`knowledge_docs=null`。
- Replay CLI：`--help` exit 0；缺失 canary 路径 exit 1 且只输出 `TRACE_REPLAY_ERROR`。
- 真实 Uvicorn 子进程：`/health` ready；带 canary path/query 的请求未出现在 stdout/stderr。
- 最终独立 code review：Critical 0；Important 代码问题 0；当前 working-tree 行为 verdict=`READY`。
- P0.5 后端提交：`5a5239e fix(safety): harden medical evidence boundaries`；未推送。
- P6 fresh Python 3.11.9：`pip check`、`import src.main`、`compileall`、PowerShell parser、Compose default/files/graph 均 exit 0；全量 `228 passed, 3 skipped in 48.83s`。
- P6 Alembic 隔离往返：随机数据库 `upgrade 56b80cf07752` 后插入 sentinel，再 `upgrade head -> downgrade -1 -> upgrade head`；新旧列名、comment、revision 和原值三次校验通过，临时数据库已在 `finally` 删除。
- P6 focused/P0.5 回归：`114 passed in 8.41s`；P6-B task reviewer Critical 0、Important 0、Approved。
- P6 清理了经 Compose project/working-dir 标签确认的旧 Milvus/etcd/Attu orphan 容器和仓库内对应 bind-volume 目录；未操作其他项目容器或 volume。
- 前端历史基线提交为 `c1f29bb feat(web): add mock-first dashboard assets`；其当时 build/lint 失败记录仅是历史快照。2026-07-12 当前工作区复验：`npm test` 为 16 files / 95 tests passed，`npm run lint` exit 0，`npm run build` exit 0；已实施默认关闭、lazy-loaded 的 `/demo` 控制台。
- 本轮未读取、删除或重写历史私有 trace/log/data。
- `feba827` 后 `git status --short` 无输出；提交均保留在本地分支，未 push。

## 文档治理规则

- 当前状态、最新测试结果和下一工作 ID 只维护在本文件。
- `docs/resume-interview/09-*`、`10-*`、`11-*` 保留为历史审计、完成记录和路线设计，不再自称当前事实源。
- 简历/故事库只引用本 manifest，不复制易过期测试数字。
- 新任务使用唯一 ID；历史编号只作为历史记录保留，不再复用。

## P6-P8 Goal 最终权威结论（2026-07-12）

> 本节覆盖上文仍将 P4-AB、P7-CORE、P4-C、P8-DEMO 标为当前项、待完成或“仅设计”的旧状态。实现提交范围为 `c52de31..3d4259e`；当前能力仍以源码、版本化数据和实测为准。

- `P6-CORE` 完成：Chroma 是唯一运行时向量后端；`pymilvus`、Milvus client/store/config、Milvus/etcd/Attu Compose 服务和 volume 已退出当前运行面。默认 Compose 仅 PostgreSQL/Redis，`files`/`graph` 分别增加 MinIO/Neo4j。实际 Alembic head 为 `8b4e1f7ca2d9`，`milvus_doc_id` 通过可逆迁移保数据改名为 `vector_doc_id`。
- `P4-AB` 完成：Knowledge 工具、Registry 与生产 `ReActToolRunner` 已贯通结构化 `EvidencePacket`；稳定 evidence/source ID、来源类型、引用映射、分数、角色权限与冻结快照进入唯一确定性 Evidence/Safety Gate。空证据、全空/全失败、非法引用、冲突、越权、SQL 安全拒绝、Judge 异常、direct-final、max-step 与 force-summary 均 fail-closed；public chat 仍固定 patient，Drug/legacy framework 裸模型入口继续禁用。
- `P7-CORE` 完成：minimal 不依赖 Docker，standard 以 PostgreSQL/Redis 为必要依赖；依赖探测有界，禁用依赖不调用。`/health` 仅表示进程存活，`/health/deps` 返回稳定 `trace_id/enabled/ok/ready/code/latency` 与 Chroma collection/record 计数。setup/start/stop/smoke/verify 脚本使用 `$PSScriptRoot` 和项目 PID 文件，停止前校验 PID、命令行与项目路径。
- `P4-C` 完成：独立 Critic 使用严格结构化输出、超时和 prompt-injection 防护；不调用工具、不改写答案、不改变权限。每请求最多一次 Critic、最多一次补检索，补检索后回到确定性 Gate 并终止。版本化 synthetic calibration 输出 action confusion matrix、macro-F1、unsafe false-negative、over-block、unsupported-claim 与 P50/P95 latency。默认仍为 `shadow`，`enforcement_eligible=false`，未启用全量 `enforce_high_risk`。
- `P8-DEMO` 完成：四类 deterministic 药物安全案例真实执行生产 Runner、Registry、Gate、Critic 路由、`AgentTracer` 与 Benchmark/report，生成逐案例 JSON/Markdown、脱敏 trace 和汇总报告，并标记 `DETERMINISTIC FIXTURE/DEMO`、`FIXTURE ONLY`、`NOT A PRODUCTION OR CLINICAL BASELINE`。live 缺 key、服务不可用或未配置执行分别稳定返回 20/21/22，不回退为 fixture 冒充 live。

### 本 Goal 最终实测

- 全新独立 Python 3.11.9 venv、34 条直接依赖：`pip check`、`import src.main`、`compileall` 通过；全量 `pytest` 为 `1034 passed, 6 skipped in 75.51s`。
- Alembic 隔离 PostgreSQL：`upgrade 56b80cf07752` 后插入 sentinel，再执行 `upgrade head -> downgrade -1 -> upgrade head`；revision、列名、comment 和原值均保持正确，临时数据库已清理。
- Compose resolved services：default=`postgres, redis`；files 额外 `minio`；graph 额外 `neo4j`；无 Milvus/etcd/Attu。
- 真实 minimal：API 端口 `18184`，启动、smoke、P8、health 契约、停止与端口释放通过；PostgreSQL/Redis/MinIO/Neo4j 均 disabled。
- 真实 standard：API `18280`、PostgreSQL `15432`、Redis `16379`、Redis UI `18001`；PostgreSQL/Redis ready，P8 4/4，停止后端口释放且项目 Compose 资源清理。
- `verify_local.ps1` 通过 pip/import/compileall/pytest、6 个 PowerShell parser、P8 4/4、Compose 三配置、Milvus runtime residual、unsafe script 和 `git diff --check`。
- Milvus allowlist 扫描 275 个历史/迁移/测试命中、违规 0；生产源码硬编码本机路径/secret 0；raw exception 输出模式 0；P8 artifact forbidden canary 0；fixture manifest 15/15、dataset manifest 4/4。

### 仍然有效的限制

- fixture 与 synthetic calibration 只证明受控链路、规则和报告可复现；未验证真实 LLM、真实临床质量或人工专家一致性。
- live 仅验证缺 key/服务/配置的安全退出契约，未配置真实 live 执行。
- 未获得真实校准与人工抽样证据前，Critic 继续保持 shadow；P4-D 不在本 Goal。
- 本轮未读取、删除或重写历史私有 trace/log/data；`app/**`、Demo API/前端和面试测试并行工作不属于本 Goal，也未被本 Goal 暂存或提交。

## P6-P8 安全加固补充验收（2026-07-12，`15d439b`）

> 本节覆盖上文 `c52de31..3d4259e`、`1034 passed, 6 skipped` 和旧端口数字；最终实现验证目标为 `15d439bccb2c6bdf8b30e5a62ffe46cd9198cd3b`。

- 非低风险回答现在必须与按 citation 顺序渲染的 `claim_key：claim_value [citation_id]` 原字符串严格相等；前后空白、额外结论、改写、遗漏和逆序均以 `unsupported_claim` fail-closed。Graph/SQL 通用结果不再按字段名提升为可信 claim。
- P8 使用正式 `drug_safety_demo_v2:2.0.0` dataset/manifest/fixture；Benchmark 直接读取版本化 dataset，不再运行时补 claim 或写临时 calibration dataset。自定义 dataset 的 name/version/path/size/SHA-256/case_count 均从同名 manifest 校验。
- 全新 detached worktree 与 Python 3.11.9 venv：`verify_local.ps1` 全 PASS；全量 `pytest` 为 `1001 passed, 4 skipped in 77.34s`，同时通过 pip check、`import src.main`、compileall、6 个 PowerShell parser、P8 4/4、Compose default/files/graph、Milvus/危险脚本残留和 `git diff --check`。
- Alembic 独立 PostgreSQL：旧 head `56b80cf07752` 插入 sentinel 后 `upgrade head -> downgrade -1 -> upgrade head`；revision、列名、comment 与原值三阶段通过，端口、容器、网络和临时 bind data 均清理。
- minimal `18384` 与 standard `18385` 均完成 start/smoke/P8/stop；standard PostgreSQL `15433`、Redis `16380` ready，Redis UI `18002`；停止后四端口与专属 Compose project 均释放。
- Milvus allowlist 精确为 6 个 migration/兼容拒绝/测试文件，运行时违规 0；P8 v2 产物无敏感 JSON key、DSN、本机用户路径、traceback、secret/canary。live 缺 key 实跑返回 exit 20 与 `live_demo_skipped:model_key_missing`。

限制保持不变：fixture/synthetic 不代表真实临床或模型质量；Critic 保持 shadow，P4-D 不在范围；共享主工作区仍含其他任务修改，本 Goal 不回滚、不暂存、不提交这些修改。

## P6-P8 主线程最终审计收口（2026-07-12，`dd0aa8c`）

> 按用户最新指令，本轮不使用子 agent，由主线程对 `c52de31..HEAD` 逐项复审。此前 reviewer 429 pending 状态由本节覆盖。

- 审计发现并修复 2 个 Important：生产 Runner 在 Gate 前 `.strip()` 候选答案，导致外层空白可绕过原字符串绑定；`ToolExecutor` 把 `str(last_error)` 保存在共享 `ToolResult.error_message`。对应提交为 `96a36d4`、`dd0aa8c`，均有 RED -> GREEN 回归。
- 修复后复审结论：Critical=0，Important=0。fixture/synthetic、Critic shadow、未执行真实 live 模型和共享工作区外部修改仍是明确限制，不计为代码缺陷。
- final detached worktree `dd0aa8c` 使用全新 Python 3.11.9 venv；`verify_local.ps1` 全 PASS，全量 `pytest` 为 `1004 passed, 4 skipped in 78.37s`，并通过 pip check、`import src.main`、compileall、6 个 PowerShell parser、P8 4/4、Compose default/files/graph、残留扫描和 `git diff --check`。
- final-head Alembic 独立 PostgreSQL 在端口 `15438` 完成 `upgrade 56b80cf07752 -> head -> downgrade -1 -> head`；revision、列名、comment、sentinel 原值三阶段通过，专属容器、网络、端口和 bind data 已清理。
- final-head minimal `18486` 与 standard `18487` 均完成 start/smoke/P8/stop；standard PostgreSQL `15437`、Redis `16382` ready，Redis UI `18004`；停止后全部端口与专属 Compose project 释放。
- live 缺 key 返回 exit 20；P8 v2 manifest 15/15；广义 Milvus/etcd/Attu 名称 allowlist 为 7 个文件（含扫描器自身），运行时违规 0；P8 隐私扫描、源码 raw-exception 扫描和最终资源残留检查均为 0。
