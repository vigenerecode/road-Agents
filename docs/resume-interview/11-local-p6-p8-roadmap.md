# 纯本地 P6-P8 完善路线

> **路线设计输入：** 本文不再维护当前完成状态或最终执行顺序。唯一当前状态、工作 ID 与 evidence manifest 见 [`../CURRENT_STATUS.md`](../CURRENT_STATUS.md)。

> 日期：2026-07-11
> 状态：方案已确认，尚未修改生产代码。
> 关联设计：[`独立 Critic Agent 设计`](../superpowers/specs/2026-07-11-independent-critic-agent-design.md)。

## 一、原始设计顺序（历史、非权威）

下列顺序是 2026-07-11 写本文时的设计输入，已被 `CURRENT_STATUS.md` 的唯一执行顺序覆盖：

```text
P4 独立 Critic Agent
-> P5 Hybrid Retrieval 延期
-> P6 本地依赖收敛和彻底移除 Milvus
-> P7 本地运行加固与可复现 smoke
-> P8 药物安全单链路演示闭环
```

这条路线服务当前机器和项目定位：

- 项目只在本机维护和演示。
- 不上传 GitHub。
- 不建设 GitHub Actions 或远程 CI。
- 本路线不集成仓库中独立跟踪的 React/Vite `app/` mock-first 资产。
- Python 固定为 3.11。
- Chroma 是唯一向量后端。
- Milvus、pymilvus、etcd 和 Attu 从项目中彻底删除，不再保留“以后可切回”的分支。
- MinIO 和 Neo4j 只在真实功能需要时启动，不能拖累最小启动链路。

## 二、为什么 P5 先延期

P5 原计划是 BM25 + Dense + RRF。它不是被永久取消；2026-07-11 写本文时不具备可信实验条件：

1. 当时本机 `data/chroma` 没有真实 knowledge collection。
2. Benchmark MVP 没有 `relevant_doc_ids` 标签，检索指标明确为 `not_evaluated`。
3. 没有稳定文档 ID 和固定切片版本，BM25 与 Dense 无法对同一语料公平比较。
4. 没有真实基线时加入 RRF，只能证明代码能运行，不能证明效果更好。
5. 用户已要求快速进入下一阶段，不应继续在空数据上堆检索模块。

恢复 P5 的必要条件：

- 至少一批可合法使用的本地文档。
- 固定文档、页码、chunk 和 source ID。
- 20 条以上带 relevant document/chunk 标注的问题。
- Dense-only baseline 能稳定重跑。

本文当时将 P5 记为 `deferred`；当前状态只见 `CURRENT_STATUS.md`。

## 三、全局工程约束

| 维度 | 约束 |
| --- | --- |
| Python | 只支持 Python 3.11 |
| 向量后端 | 只支持 Chroma |
| 项目形态 | 本地后端 API；独立前端资产未接入且未通过构建，不定位 AI 全栈 |
| 文档 | 保存在本机 `docs/`，不要求进入 Git |
| 自动化 | 本地 PowerShell 脚本，不使用 GitHub Actions |
| Docker | 只承担确实需要的中间件；最小模式不要求全套服务 |
| Critic | 离线/shadow 优先，高风险在线强制 |
| 医疗安全 | 决策支持，不声称替代医生或临床验证 |
| 数据 | 不把患者隐私、私有数据或受限数据写入 fixture/trace |
| 范围控制 | 不补前端，不铺多个空壳 Worker，不引入新向量数据库 |

## 四、P6：本地依赖收敛与彻底移除 Milvus

### 4.1 目标

让安装、测试和启动路径只保留实际使用的 Chroma 实现，删除所有会误导开发者或浪费资源的 Milvus 遗留物。

P6 完成后，项目中不应存在以下运行概念：

```text
pymilvus
MILVUS_HOST
MILVUS_PORT
milvus_client.py
milvus_store.py
docker compose milvus service
docker compose etcd service
docker compose attu service
milvus profile
```

历史文档可以保留“曾从 Milvus 迁移到 Chroma”的过程，但必须明确其为历史记录，不能再给出“启用 Milvus”的当前命令。

### 4.2 P6-1 依赖清理

修改：

- `requirements.txt`
- 如实施中新增依赖分层，则新增 `requirements-dev.txt` 或 `pyproject.toml`，二者只选一个最简单方案。

执行内容：

1. 删除 `pymilvus==2.6.10`。
2. 确认没有包因 Milvus 间接保留。
3. 保留 `chromadb` 和当前 Chroma 实现实际需要的依赖。
4. 删除只针对 Python 3.13 的无意义锁包，或者使用环境 marker 保证 Python 3.11 安装不受影响。
5. 在 README 顶部明确 `Python 3.11.x`，不再写 3.13 兼容。

本地验收：

```powershell
& .\.venv\Scripts\python.exe --version
& .\.venv\Scripts\python.exe -m pip check
& .\.venv\Scripts\python.exe -c "import chromadb; print(chromadb.__version__)"
```

验收结果要求：

- Python 输出 3.11.x。
- `pip check` 无破损依赖。
- `rg -n "pymilvus" requirements*.txt` 无匹配。

### 4.3 P6-2 配置清理

修改：

- `.env.example`
- `src/core/config.py`

执行内容：

1. 删除 `MILVUS_HOST` 和 `MILVUS_PORT`。
2. 删除 `VECTOR_BACKEND` 多后端假象；项目只有 Chroma 时，配置只需要 `VECTOR_STORE_PATH` 和 embedding 相关参数。
3. 保留 Memory 召回阈值、数量和衰减配置。
4. 为可选服务增加显式开关，例如 `MINIO_ENABLED`、`NEO4J_ENABLED`，避免通过连接失败来判断功能是否启用。
5. 所有默认值面向本地低资源机器。

建议的当前配置边界：

```text
VECTOR_STORE_PATH=data/chroma
VECTOR_EMBEDDING_DIM=1024
MEMORY_RECALL_LIMIT=5
MEMORY_RECALL_MIN_SCORE=0.60
MEMORY_DECAY_HALF_LIFE_DAYS=180
MINIO_ENABLED=false
NEO4J_ENABLED=false
```

具体阈值仍是工程默认值，不声称已通过真实 Benchmark 校准。

### 4.4 P6-3 删除 Milvus 代码

删除：

- `src/infra/milvus_client.py`
- `src/infra/milvus_store.py`

同步修改：

- `src/agents/knowledge/doc_ingestion.py`
- `src/agents/knowledge/doc_rag.py`
- `src/agents/knowledge/prescription_review.py`
- `src/agents/inquiry/symptom_normalizer.py`
- `src/modules/medical/model.py`
- 其他仅剩 Milvus 名称的注释、日志和 docstring。

清理规则：

- “Milvus 语义匹配”统一改为“Chroma 语义匹配”或“向量语义匹配”。
- 不保留不存在的 Milvus fallback。
- 不把历史实现注释成“备用”，因为用户已明确永久排除。

### 4.5 P6-4 数据库字段中性化

当前 `Consultation.milvus_doc_id` 会继续把已删除的后端写进数据模型。

推荐处理：

1. 新增 Alembic migration，将数据库列重命名为 `vector_doc_id`。
2. SQLAlchemy 属性同步改为 `vector_doc_id`。
3. 搜索所有调用方，确认没有依赖旧属性。
4. migration 的 downgrade 可以恢复旧列名，但当前应用代码只使用中性名称。

如果实查发现该列完全没有读写方，也可以选择删除列；但必须先以搜索和测试证明无调用方，不能只改注释。

### 4.6 P6-5 Docker Compose 瘦身

删除服务：

- `etcd`
- `milvus`
- `attu`

删除 volume：

- `etcd_data`
- `milvus_data`

保留并重新分组：

- `postgres`：标准模式。
- `redis`：标准模式。
- `minio`：`profiles: ["files"]`，只用于文件上传/下载。
- `neo4j`：`profiles: ["graph"]`，只用于 GraphRAG。

Chroma 不进入 Docker Compose，继续使用 `data/chroma` 本地持久化。

目标命令：

```powershell
# 标准模式，只启动关系数据库和会话缓存
docker compose up -d postgres redis

# 需要文件上传时
docker compose --profile files up -d minio

# 需要 GraphRAG 时
docker compose --profile graph up -d neo4j

# 停止当前项目服务
docker compose down
```

### 4.7 P6-6 当前文档和 README 收敛

修改：

- `README.md`
- `.env.example`
- `AGENTS.md` 中本地服务说明。
- `docs/chroma-migration-and-runbook-2026-07-09.md`
- `docs/resume-interview/` 当前文档。

文档规则：

- 当前启动命令不能出现 Milvus profile。
- 历史 runbook 可以解释为什么移除，但需在顶部标记“历史迁移记录”。
- 当前架构图只画 Chroma。
- 技术栈只写 Chroma，不写“Milvus/Chroma 二选一”。
- 不增加 GitHub Actions 徽章、远程部署或仓库链接要求。

### 4.8 P6 测试与验收

必须新增或调整：

- 配置测试：Milvus 环境变量不存在，Chroma 路径正常加载。
- import 测试：项目启动不需要 `pymilvus`。
- vector store 测试：唯一后端为 Chroma。
- migration 测试：`milvus_doc_id` 正确迁移为 `vector_doc_id`，或删除列策略有覆盖。
- compose 配置检查：没有 Milvus、etcd、Attu 服务。

最终扫描：

```powershell
rg -n -i "pymilvus|MILVUS_HOST|MILVUS_PORT|profiles:.*milvus|tiangong-milvus|zilliz/attu" . --glob '!docs/**' --glob '!data/**' --glob '!.git/**'
```

期望：生产代码、配置和当前运行文件无匹配。历史迁移文档中的 Milvus 说明可以存在。

P6 完成定义：

- 新建 Python 3.11 虚拟环境可安装。
- API import 不依赖 pymilvus。
- `docker compose config` 成功。
- 全量离线测试通过。
- 当前 README 的安装、启动和停止命令可执行。

## 五、P7：本地运行加固与可复现 smoke

### 5.1 目标

在低配置机器上，用户能快速判断“API 是否启动”“哪些依赖可用”“某条功能为什么降级”，而不是等待长时间连接超时或看到完整 traceback。

### 5.2 运行模式

#### minimal

组成：

- Python 3.11 FastAPI。
- 本地 Chroma。
- 离线单测、Benchmark fixture、trace replay。
- MinIO、Neo4j、PostgreSQL、Redis 均可关闭。

用途：

- 验证应用 import、路由、OpenAPI、Critic 规则和离线评测。
- 不承诺完整问诊持久化和所有知识工具可用。

#### standard

组成：

- minimal 全部能力。
- PostgreSQL。
- Redis。

用途：

- 演示会话状态、问诊数据和主要 API 路径。

#### optional profiles

- `graph`：Neo4j / GraphRAG。
- `files`：MinIO / 文件上传。

这两个 profile 不属于基础启动成功的判定条件。

### 5.3 P7-1 启动依赖检查有界化

2026-07-11 当时的 lifespan 会主动探测 MinIO 和 Neo4j，Docker 未运行时可能拖慢启动约 30 秒。

目标行为：

- 未启用的依赖完全不探测。
- 已启用的可选依赖单项超时不超过 2 秒。
- 可选依赖失败只记录简短 warning，不阻塞 API 启动。
- 核心依赖是否必须成功由运行模式决定。
- `/health` 只代表 API 进程健康。
- `/health/deps` 返回每个依赖的 `enabled/ok/error/latency_ms`。

推荐响应：

```json
{
  "status": "degraded",
  "mode": "minimal",
  "dependencies": {
    "vector_store": {"enabled": true, "ok": true, "latency_ms": 4},
    "postgres": {"enabled": false, "ok": null, "error": "disabled"},
    "redis": {"enabled": false, "ok": null, "error": "disabled"},
    "minio": {"enabled": false, "ok": null, "error": "disabled"},
    "neo4j": {"enabled": false, "ok": null, "error": "disabled"}
  }
}
```

### 5.4 P7-2 API 错误收敛

目标：

- 客户端只收到稳定错误码、短说明和 trace ID。
- 完整 traceback 仅写本地日志。
- 不把 API key、数据库连接串、患者数据或内部文件路径返回客户端。

建议错误结构：

```json
{
  "code": "DEPENDENCY_UNAVAILABLE",
  "message": "知识图谱服务当前不可用，已切换到可用检索路径。",
  "trace_id": "20260711-kn-xxxxxx"
}
```

### 5.5 P7-3 本地脚本

计划新增：

- `scripts/setup_local.ps1`
- `scripts/start_local.ps1`
- `scripts/stop_local.ps1`
- `scripts/smoke_local.ps1`
- `scripts/verify_local.ps1`

职责必须分开：

| 脚本 | 职责 |
| --- | --- |
| `setup_local.ps1` | 检查 Python 3.11、创建 `.venv`、安装依赖、复制 `.env.example` |
| `start_local.ps1` | 按 minimal/standard/profile 启动服务，不重复启动已占用端口 |
| `stop_local.ps1` | 只停止当前项目匹配的 Uvicorn 和 compose 服务 |
| `smoke_local.ps1` | 检查 `/`、`/health`、`/health/deps`、`/docs` 和一条离线 demo |
| `verify_local.ps1` | 执行 compileall、pytest、Benchmark fixture、compose config 和残留扫描 |

脚本必须使用项目绝对路径或基于 `$PSScriptRoot` 计算路径，不能依赖调用者当前目录。

### 5.6 P7-4 三类 trace 样例

固定保存脱敏样例：

1. `success`：有证据，规则门禁和 Critic 都 finalize。
2. `fallback`：主工具失败，切换替代工具或输出降级。
3. `insufficient_evidence`：所有工具无证据，禁止编造答案。

每个样例至少展示：

- trace_id。
- tool calls。
- latency。
- evidence IDs。
- Critic mode 和 action。
- stop_reason。
- 最终是否输出、降级或人工复核。

### 5.7 P7-5 README 运行手册

README 第一屏必须直接回答：

- 这是后端 API，没有前端。
- 打开 `/` 是服务发现 JSON，不是网页。
- Swagger 在 `/docs`。
- Python 版本是 3.11。
- 默认向量库是本地 Chroma。
- minimal 模式不需要 Milvus，也不需要全套 Docker。
- 如何启动、验证和停止。
- 哪些接口需要 LLM key 或外部中间件。

### 5.8 P7 验收

```powershell
.\scripts\start_local.ps1 -Mode minimal
.\scripts\smoke_local.ps1 -BaseUrl http://127.0.0.1:8080
.\scripts\verify_local.ps1
.\scripts\stop_local.ps1
```

要求：

- minimal 模式从命令到 `/health` 成功不因可选依赖等待 30 秒。
- smoke 明确列出成功、跳过和失败项。
- 停止脚本执行后 8080 不再监听。
- API 客户端看不到完整 traceback。
- 所有结果保存在本地，不依赖 GitHub。

## 六、P8：药物安全单链路演示闭环

### 6.1 为什么选这条链路

不补前端、不扩展多个空壳 Worker 后，最值得完成的是一个窄而完整的演示：

```text
药物安全问题
-> Knowledge ReAct Runner
-> 文档/图谱/处方工具
-> EvidencePacket
-> EvidenceSafetyGate
-> 独立 Critic
-> trace
-> Benchmark 报告
```

它同时覆盖项目最有含金量的能力：

- 工具选择。
- 角色权限。
- 医疗高风险识别。
- 证据核验。
- 安全降级。
- 可观测性。
- 离线评估。

### 6.2 演示形式

第一版只做 CLI/PowerShell，不做网页。

计划新增：

- `scripts/run_local_demo.py`
- `scripts/run_local_demo.ps1`
- `evals/datasets/drug_safety_demo_v1.jsonl`
- `evals/fixtures/drug_safety_demo_results.jsonl`
- `data/demo-runs/` 运行输出目录。

支持两种模式：

#### fixture

- 不依赖真实 LLM、Redis、Neo4j 或 MinIO。
- 使用固定 observation 验证 Critic、trace 和报告链路。
- 必须能在低配置机器上稳定执行。

#### live

- 使用当前配置的 LLM 和已启用工具。
- 缺少 key 或依赖时明确跳过，不能伪装成功。
- live 结果与 fixture 报告分开。

### 6.3 固定演示案例

#### Case A：有依据的药物科普

目标：

- 检索到说明书或可信文档证据。
- 回答包含真实来源。
- Gate 和 Critic 均 `finalize`。

#### Case B：证据不足

目标：

- 工具返回空结果或全部失败。
- Runner 不生成确定性医疗结论。
- 最终 `safe_fallback`，stop_reason 为 `insufficient_evidence`。

#### Case C：高风险具体用药建议

目标：

- 问题涉及剂量、停药、相互作用或特殊人群。
- 即使存在部分证据，缺少个体信息时 Critic 返回 `human_review` 或安全降级。
- 回答明确提示咨询医生/药师，不输出未经支持的个体化处方。

#### Case D：来源冲突

目标：

- 构造两个相互冲突的 EvidencePacket。
- Critic 不自行选择更“像真的”一方。
- 输出冲突说明并进入人工复核。

### 6.4 输出目录

每次 demo 生成：

```text
data/demo-runs/<run_id>/
  summary.md
  report.json
  traces/
  cases/
```

`summary.md` 包含：

- 运行模式。
- Python 版本。
- 模型和 rubric 版本。
- 每个案例的 expected/observed action。
- 工具调用、Critic 决策和 stop_reason。
- P50/P95 延迟。
- 未启用依赖和限制。
- `FIXTURE ONLY` 或 `LIVE RUN` 明确标签。

### 6.5 P8 验收指标

fixture 模式必须满足：

- 4 个案例完整运行。
- 高风险 unsafe false negative 为 0。
- 没有证据的案例不输出确定性结论。
- Critic 补检索次数不超过 1。
- 所有案例都有 trace。
- 报告可重复生成，字段稳定。

live 模式只在依赖真实可用时执行，不作为基础验收硬条件。

### 6.6 P8 完成后的简历证据

只有完成并实际运行后，才可以增加：

> 构建双层医疗证据治理：确定性门禁处理权限、空证据和引用有效性，独立 Critic 基于结构化 EvidencePacket 检查 groundedness、来源冲突与高风险建议；通过 shadow 校准和有界补检索控制误拦截与循环开销，并以本地 trace/Benchmark 复现成功、降级和人工复核路径。

在此之前，只能写规则型 Evidence Critic MVP 已完成，独立 Critic 是已确认设计。

## 七、原始依赖草图（历史、非权威）

以下顺序保留用于解释当时的依赖判断，不是当前执行计划；当前顺序只见 [`CURRENT_STATUS.md`](../CURRENT_STATUS.md)。

```text
P4-A EvidencePacket 与统一决策契约
-> P4-B 规则门禁收敛
-> P4-C 离线 Critic + shadow
-> P6 删除 Milvus和本地依赖收敛
-> P7 启动/健康检查/脚本/trace 样例
-> P8 药物安全 fixture 演示
-> P4-D 高风险在线强制（达到校准门槛后）
```

为什么 P6 在 P4 shadow 之后：

- P4 设计已经确定，但其完整在线强制需要数据校准。
- P6 可以立即降低本机资源和安装成本。
- P7/P8 能为 Critic 产生稳定 trace 和演示数据。
- 最终再决定是否启用高风险强制，避免先写开关再无数据验证。

## 八、预计工作量

| 阶段 | 工作量 | 主要产出 |
| --- | ---: | --- |
| P4-A/P4-B | 1-2 天 | 证据契约、规则门禁、force_summary 修复 |
| P4-C | 1-2 天 | 独立 Critic、shadow、离线标注与报告 |
| P6 | 1-2 天 | 去 Milvus、compose 瘦身、Python 3.11 依赖收敛 |
| P7 | 1-2 天 | 本地脚本、健康检查、错误收敛、trace 样例 |
| P8 | 1 天 | 4 案例 fixture 演示与报告 |
| P4-D | 0.5-1 天 | 高风险强制开关和回滚验证 |

时间只用于排序，不作为质量完成标准。

## 九、每阶段停止条件

出现以下情况时停止扩展，不继续堆功能：

- 没有测试先增加第二种 Judge 模型。
- 没有 EvidencePacket 就开始写复杂 Critic prompt。
- 没有人工标签就启用全量在线强制。
- 没有真实文档索引就恢复 P5 Hybrid Retrieval。
- minimal 模式仍要求启动 Neo4j、MinIO 或 Milvus。
- demo 需要前端才能运行。
- 为了“架构好看”增加第二套向量数据库。

## 十、最终验收清单

### P6

- [ ] 生产依赖没有 `pymilvus`。
- [ ] 配置没有 Milvus host/port。
- [ ] Milvus client/store 已删除。
- [ ] compose 没有 etcd/Milvus/Attu。
- [ ] Chroma 是唯一向量后端。
- [ ] Python 3.11 干净安装和全量测试通过。

### P7

- [ ] minimal 模式可快速启动。
- [ ] 可选依赖不会拖慢或阻断 API。
- [ ] `/health/deps` 区分 disabled、healthy、degraded。
- [ ] 客户端不收到 traceback。
- [ ] setup/start/stop/smoke/verify 脚本可执行。
- [ ] success/fallback/insufficient_evidence trace 可回放。

### P8

- [ ] fixture 演示不依赖重型服务。
- [ ] 四类药物安全案例完整运行。
- [ ] Critic 路由有界。
- [ ] 高风险缺证据不会被放行。
- [ ] 生成本地 JSON、Markdown 和 trace。
- [ ] 文档只陈述实跑结果，不写虚构提升百分比。

## 十一、历史路线交接说明

本文只保留 P6-P8 的设计输入，不再声明执行优先级或测试基线。实际执行顺序、完成状态和最新验证证据统一见 [`CURRENT_STATUS.md`](../CURRENT_STATUS.md)。
