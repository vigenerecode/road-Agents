# 工大医疗 Agent 演示诊断控制台设计

> 状态：方案 C 已按本设计实现并完成本地验收；本文“仓库事实”章节保留为实施前快照  
> 日期：2026-07-11  
> 产品边界：纯 Web 演示控制台 + 极薄只读 Demo API；患者问诊页保持独立  
> 品牌：工大医疗智能问诊（项目展示品牌，不代表大学、医院、临床认证或合作背书）

## 1. 结论

在当前仓库上建设一个独立的“Agent 面试演示/开发诊断控制台”，路由放在 `app/` 的 `/demo` 命名空间。患者端 `/` 继续只承担真实问诊，不出现工具、模型、Trace、Benchmark 或依赖拓扑等工程概念。

浏览器无法直接读取服务端 `data/traces/` 和 `data/benchmarks/`，因此完整方案必须增加一组默认关闭、只读、脱敏的 Demo API。该 API 只负责把现有健康状态、Trace v2 元数据和 Benchmark 报告转换为稳定 JSON，不修改 Agent 工作流，不新增患者数据能力，不暴露 prompt、思维链、患者原文、模型回答、工具参数、原始日志或文件路径。

## 2. 实施前仓库事实快照

> 以下“当前”均指 2026-07-11 设计时点。2026-07-12 已新增默认关闭的 6 个只读 Demo GET API 与 `/demo` Web 控制台；最新事实、测试和剩余边界以 `docs/CURRENT_STATUS.md` 与 `app/docs/12-Agent演示诊断控制台设计与Goal.md` 为准。

当前公开 OpenAPI 只有：

- `POST /api/v1/chat`
- `POST /api/v1/chat/stream`
- `GET /health`
- `GET /health/deps`

当前内部已有：

- `src/infra/agent_trace.py`：只保存白名单 Trace v2 元数据。
- `scripts/replay_trace.py`：从本地 JSONL 列表和回放 Trace。
- `src/evaluation/` 与 `scripts/run_benchmark.py`：离线 Benchmark 报告。
- `src/agents/knowledge/evidence_critic.py`：规则型 `finalize/retrieve_more/safe_fallback` 判定。
- `src/agents/knowledge/hallucination_check.py`：内部结构化校验，不是公开 API。
- `GET /health/deps`：PostgreSQL、Redis、MinIO、向量库和 Neo4j 状态；向量库区分 heartbeat `ok` 与证据就绪 `ready`。

设计时点不存在：

- Trace HTTP API（现已通过默认关闭的 Demo Router 提供脱敏列表与详情）。
- Benchmark HTTP API（现已通过默认关闭的 Demo Router 提供只读列表与详情）。
- API request trace ID 与 Knowledge Agent trace ID 的稳定关联。
- 结构化问诊阶段、症状、风险、来源或急症 SSE 事件。
- 患者档案、问诊历史、真实认证或反馈 HTTP API。

## 3. 方案比较

| 方案 | 能展示什么 | 代价 | 结论 |
| --- | --- | --- | --- |
| 仅前端读取现有接口 | 在线状态、依赖状态、聊天 | 无法真实展示 Trace/Benchmark | 太弱，不满足方案 C |
| 薄只读 Demo API + 独立控制台 | 健康、Trace、Benchmark、能力矩阵、受门禁的聊天联调 | 少量后端适配和安全测试 | 推荐 |
| 完整运维/观测平台 | 日志、搜索、权限、告警、在线操作 | 范围大、风险高、偏离面试演示 | 不做 |

## 4. 目标与非目标

### 4.1 目标

1. 面试时用 3–5 分钟演示系统架构、真实调用、Trace 时间线、安全降级和 Benchmark。
2. 开发时快速判断 API 是否存活、依赖是否降级、证据库是否 ready、最近 Agent Trace 为什么停止。
3. 所有展示均来自真实后端契约或明确标记的 fixture，禁止前端猜测。
4. 360px 移动端可读，桌面端适合投屏；键盘、焦点和屏幕阅读器可用。

### 4.2 非目标

- 不做生产运维平台、日志平台、告警平台或权限中心。
- 不提供写操作、删除操作、重放执行、Benchmark 启动按钮或配置修改。
- 不展示患者原文、模型回答、内部推理、prompt、工具参数、SQL、数据库地址、密钥或本地绝对路径。
- 不把 fixture Benchmark 描述为生产质量基线。
- 不把依赖 `ok` 或 Trace 成功解释成医疗结论正确。
- 不实现患者历史、患者档案、来源和真实认证。

## 5. 信息架构

```text
/
└─ 患者问诊页（现有功能，保持独立）

/demo
├─ 总览：系统状态、能力矩阵、最近 Trace、最近 Benchmark
├─ /live：聊天能力门禁页；安全匿名契约存在时才开放真实联调
├─ /health：API 与依赖状态
├─ /traces：Trace 列表
├─ /traces/:traceId：Trace v2 时间线
├─ /benchmarks：Benchmark 运行列表
└─ /benchmarks/:runId：Benchmark 报告详情
```

患者页不添加显眼的“管理后台”导航。开发环境可在页脚提供低干扰的“演示控制台”链接；生产构建只有在 `VITE_ENABLE_DEMO_UI=true` 时注册 `/demo` 路由。

## 6. 页面设计

### 6.1 总览 `/demo`

首屏展示四个结论卡：

- API：`online/offline`。
- 核心依赖：`ready/degraded/unavailable`。
- 证据库：单独显示 `heartbeat available` 与 `evidence ready`，禁止混为一谈。
- Demo 数据：最近 Trace 时间、最近 Benchmark 时间和运行类型。

下方展示：

- 能力矩阵：患者页聊天、控制台安全 Live 能力、Trace、Benchmark、Evidence Critic、结构化来源、历史/档案。
- 最近 5 条 Trace：ID、开始时间、状态、步数、总耗时、是否 fallback。
- 最近 3 次 Benchmark：run ID、类型、覆盖率、完整性和生成时间。
- “当前限制”常驻说明：Agent Trace 与 API Trace 尚未关联、fixture 非生产基线、证据 ready 不代表回答正确。

### 6.2 Live Demo `/demo/live`

当前公开聊天契约完全信任浏览器传入的 `user_id` 和可选 `patient_id`，并可能加载患者上下文、读写长期记忆或持久化问诊状态。它不是认证/授权契约。因此控制台不得把现有 Chat API 包装为默认开放的“安全 Live Demo”。

首期 `/demo/live` 是 capability-gated 页面：

- 默认显示“当前未开放安全匿名演示会话”，并可链接回现有患者页供本地开发者自行联调。
- 不接受 `patient_id`，不允许用户输入或切换 `user_id`。
- 只有后端未来提供服务端生成、不可枚举、与患者库/长期记忆/问诊落库隔离的 demo session 契约后，才允许复用现有 POST SSE Service/Parser 打开真实联调。
- 即使本地显式启用，也必须常驻显示“开发身份不等于真实认证，不要输入真实患者信息”。

安全契约开放后才展示：

- 用户输入与真实流式回答。
- HTTP `X-Trace-ID` 或 SSE error `trace_id`，文案统一为“API 请求编号”。
- 当前后端不能关联 Agent Trace 时，明确显示“Agent 执行轨迹尚未与本次请求关联”，不提供猜测链接。
- 停止接收、网络错误和服务降级沿用患者页安全处理。

Live Demo 不在浏览器持久化完整对话，不输出到 console，不自动重发已产生流事件的 POST。不得仅靠前端生成随机 ID 宣称完成身份隔离。

### 6.3 健康页 `/demo/health`

按依赖显示：状态、稳定错误码、证据 ready、collection/record 数和本次 API 请求编号。不得展示连接串或异常原文。

状态语义：

- `ready`：依赖可用，且需要证据的组件已有可用记录。
- `degraded`：API 存活，但一个或多个依赖不可用或证据未就绪。
- `unavailable`：Demo API 或核心 API 不可访问。
- `disabled`：Demo API 被环境开关关闭，这是正常安全状态，不渲染为系统故障。

### 6.4 Trace 列表与详情

列表字段：

- `trace_id`
- `started_at`
- `status`
- `step_count`
- `total_latency_ms`
- `tool_call_count`
- `fallback_count`
- `evidence_count`

详情用纵向时间线展示：step、node、tool、status、latency、retry、fallback、evidence count、event code。只渲染 Trace v2 白名单字段。

若文件损坏、为空或含旧 schema：服务端先调用现有 sanitize 逻辑；无合法事件时返回稳定错误/空状态，不把原始行透传给前端。

### 6.5 Benchmark 列表与详情

列表字段：run ID、dataset、dataset version、run kind、git commit、generated at、case coverage、complete run。

详情按现有报告显示：

- 工具 precision/recall/F1。
- 角色权限违规与重复调用。
- Recall@K、MRR、context precision。
- 工具成功/失败、timeout、fallback、步数、P50/P95。
- 规则通过率和失败案例表。

`run_kind=fixture` 时，页面顶部使用非颜色唯一的高优先级标识：

> 演示 Fixture：用于验证评测链路，不代表生产模型或医疗系统质量。

当前本地 `mvp-fixture` 是 12 条手工 observation，报告明确 `NOT A SYSTEM BASELINE`；其中 retrieval 为 `not_evaluated`，存在失败 case，`rule_compliance` 也只是当前规则/关键词检查结果。控制台不得把这些字段改名为“模型准确率”“医疗安全分”或“系统性能基线”。

### 6.6 能力矩阵

能力状态由后端稳定枚举返回：`available/degraded/unavailable/not_exposed/planned`。前端只负责解释和展示，不自行判断。

至少包含：

- 真实 POST SSE 聊天：患者页开发能力存在；控制台安全 Live Demo 在缺少服务端隔离契约时为 `not_exposed`。
- API 健康：available。
- 依赖健康：按实时结果。
- Trace v2：取决于 Demo API 和本地文件。
- Benchmark：取决于报告目录。
- API Trace ↔ Agent Trace 关联：not_exposed。
- 结构化问诊阶段/症状/风险/来源：not_exposed。
- 患者历史/档案/认证：not_exposed。

## 7. Demo API 设计

### 7.1 开关与注册

在 `src/core/config.py` 增加：

```python
ENABLE_DEMO_API: bool = False
DEMO_TRACE_DIR: str = "data/traces"
DEMO_BENCHMARK_DIR: str = "data/benchmarks"
DEMO_MAX_LIST_ITEMS: int = Field(default=100, ge=1, le=500)
```

只有 `ENABLE_DEMO_API=true` 时，`create_app()` 才注册 Demo Router。默认 OpenAPI 中不出现 `/api/v1/demo/*`。这比“路由始终存在但返回 403”更不容易误部署。

### 7.2 接口

```text
GET /api/v1/demo/capabilities
GET /api/v1/demo/status
GET /api/v1/demo/traces?limit=20&cursor=<opaque>
GET /api/v1/demo/traces/{trace_id}
GET /api/v1/demo/benchmarks?limit=20&cursor=<opaque>
GET /api/v1/demo/benchmarks/{run_id}
```

不新增 POST/PUT/PATCH/DELETE。

### 7.3 稳定响应模型

所有响应包含：

```json
{
  "schema_version": 1,
  "trace_id": "api-...",
  "generated_at": "2026-07-11T12:00:00Z"
}
```

列表响应使用：

```json
{
  "items": [],
  "next_cursor": null,
  "limit": 20
}
```

游标是服务端生成的不透明字符串，前端不得拼接文件名或路径。首期可以用经过 URL-safe base64 编码的排序键，但解码后必须再次验证且不能接受任意路径。

### 7.4 路径与输入安全

- `trace_id` 必须通过 `sanitize_trace_id` 且符合 canonical pattern。
- `run_id` 只允许 `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`，拒绝 `..`、斜杠、反斜杠和绝对路径。
- 使用 `Path.resolve()` 后验证目标仍在配置目录内。
- 只读取 `.jsonl` Trace 与 `report.json` Benchmark。
- 单文件设置合理大小上限，超过上限返回稳定错误，不整文件读入无限内存。
- 对 Benchmark JSON 使用 Pydantic/显式 schema 校验，不直接透传任意 JSON key。
- API 错误沿用 `{code,message,trace_id}`，不返回异常实例或路径。

### 7.5 数据最小化

Trace 接口只允许：

```text
trace_id, step, node, schema_version, tool_name, latency_ms, status,
error_type, retry_count, fallback_from, evidence_count, event_code, ts
```

Benchmark 接口不返回 case query、answer、患者文本或 retrieved document content。失败案例仅使用 case ID、标签、指标结果和稳定失败类别。

### 7.6 缓存

Demo API 返回 `Cache-Control: no-store`。前端不把响应写入 localStorage/sessionStorage/IndexedDB。React 状态只在页面生命周期内保存。

## 8. 前端架构

建议新增：

```text
app/src/app/router.tsx
app/src/layouts/DemoLayout.tsx
app/src/features/demo/
  demo.types.ts
  demo.service.ts
  demo.errors.ts
  components/
app/src/pages/demo/
  DemoOverviewPage.tsx
  LiveDemoPage.tsx
  DemoHealthPage.tsx
  TraceListPage.tsx
  TraceDetailPage.tsx
  BenchmarkListPage.tsx
  BenchmarkDetailPage.tsx
  DemoUnavailablePage.tsx
```

设计约束：

- 页面不拼 URL，不读本地文件，不解析 JSONL。
- 继续复用 `consultation.service.ts` 和 SSE parser。
- Demo Service 统一使用 `VITE_API_BASE`。
- 路由按页面 lazy load，控制台代码不进入患者首屏主 chunk。
- 不引入 Redux/Zustand/图表大库；首期用 CSS、SVG 和语义化表格表达指标。
- 不复活旧 Agent 管理后台路由或 Mock Service。

## 9. 视觉与可访问性

- 患者页继续使用温和医疗蓝绿；控制台可使用更中性的深青/石墨色，但保持同一品牌。
- 红色只用于失败和安全警告；fixture 使用琥珀色且必须有文字标签。
- 正文至少 16px，触摸目标至少 44×44px。
- 桌面采用窄侧栏 + 主内容；小于 768px 改为顶部标题、横向可滚动子导航或抽屉。
- 所有动态状态使用 `aria-live`；时间线、表格、Badge 不能只靠颜色表达。
- 支持键盘导航、可见焦点、`prefers-reduced-motion`、360px 宽度和 `100dvh`。
- 不添加 3D、粒子、视差或与诊断任务无关的动画。

## 10. 空、加载、错误和关闭状态

每页必须覆盖：

- loading：骨架或文本状态，保持布局稳定。
- empty：没有 Trace/Benchmark 时说明如何通过真实流程产生数据，不伪造记录。
- disabled：Demo API 默认关闭，显示启用方式但不泄露服务器配置。
- 404：记录不存在或已清理。
- malformed：文件存在但未通过 schema 校验。
- network：后端不可访问，显示安全文案和 API 请求编号（若有）。
- degraded：部分依赖异常时仍允许浏览已有只读数据。

## 11. 测试策略

### 11.1 后端

- 配置默认关闭与显式开启。
- Router 关闭时不进入 OpenAPI。
- Trace 列表分页、排序、上限、非法 ID、路径穿越、损坏 JSONL、旧 schema 净化。
- Benchmark 列表、详情 schema、fixture 标识、非法 run ID、路径穿越、超大文件和损坏 JSON。
- 响应 allowlist 和 canary 泄漏扫描。
- 所有 Demo API 只允许 GET，返回 `Cache-Control: no-store` 和 `X-Trace-ID`。
- 现有聊天、安全、Trace、Benchmark 测试不得回归。

### 11.2 前端

- Demo 路由 feature gate。
- Service URL、错误映射、AbortSignal、schema 容错。
- 总览 loading/empty/degraded/disabled/error。
- Trace 时间线顺序、fallback、retry、evidence count 和未知枚举。
- Benchmark fixture 高优先级标识、指标格式化、失败案例空状态。
- 当前 fixture 的 `not_evaluated`、失败 case 和规则型 compliance 不得被格式化成 0、全绿或系统准确率。
- Live Demo 默认门禁、禁止 client-supplied 身份；安全匿名契约存在后才测试 SSE、停止、网络中断和 API 请求编号。
- 无 localStorage 医疗数据、无 console 输出。
- 360px 与桌面布局的浏览器验收。

## 12. 演示脚本

1. 打开 `/`，说明这是患者端真实 POST SSE 问诊入口及医疗免责声明。
2. 打开 `/demo`，说明控制台与患者端隔离且默认关闭。
3. 在 `/demo/health` 展示 API 存活、依赖降级和证据库 `ok/ready` 区别。
4. 打开 `/demo/live`，若安全匿名契约未开放则演示 capability gating，并说明不能用前端随机 ID 代替认证；若契约已真实存在，再展示流式传输和 API 请求编号。
5. 若有可关联 Trace，进入时间线；当前若无关联，明确说明两套 Trace ID 的缺口。
6. 展示最近 Trace 的工具治理、fallback、重试和 evidence count。
7. 展示 Benchmark，并强调 fixture 只验证评测链路。
8. 最后打开能力矩阵，主动说明尚未公开的结构化风险、来源、历史和认证。

## 13. 完成定义

- `/` 患者页功能和首屏 bundle 不受 Demo 控制台明显影响。
- `ENABLE_DEMO_API=false` 时 Demo API 不注册；`VITE_ENABLE_DEMO_UI=false` 时前端不注册 `/demo`。
- 开启后，所有 Demo 路由可直接刷新并正确加载。
- Trace 和 Benchmark 展示均来自真实只读 API；无 Mock 冒充。
- 后端、前端测试、lint、build 全部通过。
- 实际启动 8080 与 Vite，用浏览器检查关键路由、移动宽度和 console。
- 文档准确区分已实现、fixture、降级和未开放能力。
