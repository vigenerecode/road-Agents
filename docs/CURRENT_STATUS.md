# CURRENT_STATUS — tiangong-agent

> 唯一当前事实源。更新日期：2026-07-11；分支：`feat/memory-loop`。
>
> `docs/` 下其他审计、路线、故事库和实施记录均是历史输入或专项说明；若与本文件冲突，以本文件和当前源码/测试为准。

## 当前结论

项目当前定位是医疗 Agentic Workflow 与受控 Tool-Augmented RAG 后端，不是完全自主多 Agent，也不是已完成临床验证的医疗系统。

版本与资产边界：P0.5 后端安全基线已提交为 `5a5239e`；React/Vite mock-first 资产已作为独立原始资产提交为 `c1f29bb`；项目状态、计划与执行 ledger 已提交为 `feba827`。`app/` 与 `app.zip` 尚未接入 FastAPI 主链路，且当前 TypeScript build/lint 未通过，不构成已完成前端或 AI 全栈能力。仓库存在已跟踪的 `简历话术.docx`，本轮事实审查仍以 Markdown、源码和测试为主。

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

- 不声称真实 LLM、PostgreSQL、Redis、Neo4j、MinIO 的生产集成已通过本轮验证。
- P6 已在独立临时 Python 3.11.9 venv 从 34 个固定直接依赖完成重建；仓库旧 `.venv` 的已安装集合仍不是验收事实源。
- Chroma 当前是否 evidence-ready 以 `/health/deps` 实测为准，不能用 heartbeat 代替。
- 完整 EvidencePacket、claim-to-source、引用有效性、来源冲突和独立 Critic 尚未实现。
- 旧 JSONL trace 和 30 天日志可能含历史明文；未经用户授权，本轮不删除或重写历史文件。
- 已提交后端主线没有已集成前端；`app/` 仅作为独立 mock-first 资产跟踪，当前 build/lint 未通过，也不在 P6-P8 的集成范围。不建设 GitHub Actions，保持纯本地工作流。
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
- 前端原始资产提交：`c1f29bb feat(web): add mock-first dashboard assets`；`npm ci` 成功，但 `npm run build` 因既有类型契约漂移失败，`npm run lint` 为 74 errors/24 warnings，npm 报告 20 个依赖漏洞；不得写成可用前端。
- 本轮未读取、删除或重写历史私有 trace/log/data。
- `feba827` 后 `git status --short` 无输出；提交均保留在本地分支，未 push。

## 文档治理规则

- 当前状态、最新测试结果和下一工作 ID 只维护在本文件。
- `docs/resume-interview/09-*`、`10-*`、`11-*` 保留为历史审计、完成记录和路线设计，不再自称当前事实源。
- 简历/故事库只引用本 manifest，不复制易过期测试数字。
- 新任务使用唯一 ID；历史编号只作为历史记录保留，不再复用。
