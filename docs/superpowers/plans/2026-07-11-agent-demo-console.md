# 工大医疗 Agent 演示诊断控制台 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不污染患者问诊页的前提下，实现默认关闭、只读、脱敏的 Agent Trace/Benchmark/Health Web 演示控制台。

**Architecture:** FastAPI 新增薄 Demo Router，将现有健康检查、Trace v2 JSONL 和 Benchmark JSON 映射为稳定只读契约；React 在 `/demo` 下建立 lazy-loaded 独立布局和页面。患者 `/` 继续复用现有 SSE 问诊能力，Demo UI 与 Demo API 均由环境开关控制。

**Tech Stack:** Python 3.11、FastAPI、Pydantic、pytest；React 19、TypeScript、Vite 7、React Router、Tailwind CSS 4、Vitest、Testing Library。

**Execution status (2026-07-12): COMPLETE.** 本计划已按 TDD 和独立审查执行。最终证据：后端 Demo focused 57 passed/2 skipped、全量 752 passed/5 skipped/1 warning、compileall 通过；前端 16 files/95 tests、lint、build 通过；默认 OpenAPI 无 Demo 路由，开启后精确 6 个 GET；真实浏览器完成启用/关闭门禁、健康、Trace、Benchmark、Live 安全门禁和响应式验收。下方复选框保留原始执行分解，不作为当前状态源；当前状态以 `docs/CURRENT_STATUS.md` 与 `.superpowers/sdd/progress.md` 为准。

**Deviation record:** `DemoUnavailablePage.tsx` 作为未接入的旧草稿保留，但关闭门禁时根本不注册 `/demo`，实际由全局 404 承担明确不可用状态，避免把关闭误实现为仅隐藏导航。浏览器 Trace 使用脱敏契约 fixture；没有安全匿名 Demo Session，因此未发送 Chat。Benchmark 契约没有 failure aggregate，前端未自行计算。真实 `/health/deps` 在本地依赖超时时约需 40–50 秒。

## Global Constraints

- 主要产品仍是 Web 前端；后端只允许新增实现浏览器展示所必需的薄只读 Demo API。
- 不修改 Agent 决策、医疗问诊、RAG、Critic 或 Benchmark 计算逻辑。
- Demo API 默认关闭、只读、无写操作、无原始文件下载。
- 不返回患者文本、模型回答、prompt、thought、arguments、observation、SQL、异常原文、连接串或本地路径。
- fixture 必须明确标注为“不是生产系统质量基线”。
- 不自动提交、推送、创建分支或 PR；计划中的 commit 步骤由当前用户约束覆盖为本地 review checkpoint。
- 保留用户已有修改；不得删除旧页面或旧目录，只能从新路由和构建引用中隔离。

---

### Task 1: 建立 Demo API 配置与注册门禁

**Files:**
- Modify: `src/core/config.py`
- Modify: `src/main.py`
- Create: `src/api/routers/demo.py`
- Test: `test/test_demo_api_gate.py`
- Modify: `.env.example`

**Interfaces:**
- Produces: `Settings.ENABLE_DEMO_API: bool`、`DEMO_TRACE_DIR`、`DEMO_BENCHMARK_DIR`、`DEMO_MAX_LIST_ITEMS`。
- Produces: 仅在开关开启时注册的 `APIRouter(prefix="/api/v1/demo")`。

- [ ] 写失败测试：默认配置下 OpenAPI 不包含 `/api/v1/demo/*`。
- [ ] 写失败测试：测试注入 `ENABLE_DEMO_API=true` 时包含 capabilities/status 路由。
- [ ] 运行 `.venv\Scripts\python.exe -m pytest test/test_demo_api_gate.py -q`，确认 RED。
- [ ] 增加配置字段、空 Router 和条件注册；清理 `get_settings` cache 的测试必须隔离。
- [ ] 为所有 Demo 响应加 `Cache-Control: no-store`，复用现有中间件的 `X-Trace-ID`。
- [ ] 运行 focused test，确认 GREEN。
- [ ] Review checkpoint：确认默认 OpenAPI 仍只有现有 4 个公开接口。

### Task 2: 定义稳定 Demo schema 与安全文件边界

**Files:**
- Create: `src/api/schemas/demo.py`
- Create: `src/services/demo_artifacts.py`
- Test: `test/test_demo_artifacts.py`

**Interfaces:**
- Produces: `CapabilityItem`、`DemoStatusResponse`、`TraceSummary`、`TraceDetailResponse`、`BenchmarkSummary`、`BenchmarkDetailResponse`。
- Produces: `validate_run_id(value: str) -> str`。
- Produces: `resolve_child_file(root: Path, identifier: str, filename: str) -> Path`。

- [ ] 写 run ID 正常值和 `../`、`..\`、绝对路径、超长值失败测试。
- [ ] 写 resolve 后越界、符号链接越界和错误后不泄露路径的失败测试。
- [ ] 写 schema `extra="forbid"` 与稳定枚举测试。
- [ ] 运行 focused test，确认 RED。
- [ ] 实现最小 allowlist schema、路径验证、文件大小上限和稳定领域异常。
- [ ] 运行 focused test，确认 GREEN。
- [ ] 运行 canary 扫描测试，确认响应序列化不含患者文本/路径标记。

### Task 3: 实现 capabilities 与聚合 status

**Files:**
- Modify: `src/api/routers/demo.py`
- Modify: `src/services/demo_artifacts.py`
- Test: `test/test_demo_status_api.py`

**Interfaces:**
- Produces: `GET /api/v1/demo/capabilities`。
- Produces: `GET /api/v1/demo/status`。

- [ ] 写 capabilities 精确状态测试，结构化风险/来源/历史/认证必须为 `not_exposed`。
- [ ] 写 status 对 API healthy、dependency degraded、vector `ok=true ready=false` 的测试。
- [ ] 写依赖探测异常时仍返回稳定 degraded 状态的测试。
- [ ] 运行 focused test，确认 RED。
- [ ] 抽取或复用 `/health/deps` 的内部状态函数，避免 Router 通过 HTTP 调自己；不得改变既有 `/health/deps` 契约。
- [ ] 实现稳定映射和请求 trace ID。
- [ ] 运行 focused test 与 `test/test_app_routes.py test/test_api_error_safety.py`。

### Task 4: 实现 Trace 列表和详情 API

**Files:**
- Modify: `src/api/routers/demo.py`
- Modify: `src/services/demo_artifacts.py`
- Test: `test/test_demo_trace_api.py`

**Interfaces:**
- Produces: `GET /api/v1/demo/traces`。
- Produces: `GET /api/v1/demo/traces/{trace_id}`。
- Consumes: `sanitize_trace_id`、`sanitize_trace_event`。

- [ ] 写按最新时间排序、limit 边界、空目录和分页游标测试。
- [ ] 写 canonical ID、非法 ID、缺失文件、损坏行、空文件、旧 schema 测试。
- [ ] 写精确 allowlist 字段测试，canary 不得出现在响应。
- [ ] 运行 focused test，确认 RED。
- [ ] 使用流式逐行读取和大小上限实现加载；每行都经过 sanitize。
- [ ] 汇总 step count、总耗时、工具次数、fallback 次数和 evidence count；所有数值设置上限。
- [ ] 运行 focused test、`test/test_agent_trace.py` 与 `test/test_log_redaction.py`。

### Task 5: 实现 Benchmark 列表和详情 API

**Files:**
- Modify: `src/api/routers/demo.py`
- Modify: `src/api/schemas/demo.py`
- Modify: `src/services/demo_artifacts.py`
- Test: `test/test_demo_benchmark_api.py`

**Interfaces:**
- Produces: `GET /api/v1/demo/benchmarks`。
- Produces: `GET /api/v1/demo/benchmarks/{run_id}`。

- [ ] 先读取当前 `data/benchmarks/mvp-fixture/report.json` 的真实结构并为允许字段建立 schema。
- [ ] 写列表排序、空目录、fixture/live、limit/cursor 测试。
- [ ] 写非法 run ID、缺失报告、损坏 JSON、未知字段、超大报告测试。
- [ ] 写详情不含 query、answer、文档内容和绝对路径的测试。
- [ ] 运行 focused test，确认 RED。
- [ ] 实现 schema 校验和视图模型映射；失败案例只返回 case ID、tags、metric flags 和稳定类别。
- [ ] 运行 focused test 与全部 Benchmark 既有测试。

### Task 6: 建立前端 Router 与 Demo feature gate

**Files:**
- Create: `app/src/app/router.tsx`
- Modify: `app/src/App.tsx`
- Modify: `app/src/main.tsx`
- Create: `app/src/layouts/DemoLayout.tsx`
- Create: `app/src/pages/demo/DemoUnavailablePage.tsx`
- Test: `app/src/app/router.test.tsx`
- Modify: `app/.env.example`

**Interfaces:**
- Produces: `/` 患者页、`/demo/*` lazy routes。
- Consumes: `import.meta.env.VITE_ENABLE_DEMO_UI`。

- [ ] 写 `/` 仍显示患者问诊且不显示后台导航的测试。
- [ ] 写 feature flag 关闭时 `/demo` 显示不可用/404，开启时渲染 DemoLayout 的测试。
- [ ] 运行 `npm test -- src/app/router.test.tsx`，确认 RED。
- [ ] 使用 React Router 建立最小路由；Demo 页面全部 lazy import。
- [ ] 不引入旧 `DashboardLayout`、AuthGuard 或 mock-first services。
- [ ] 运行 focused test 与现有 ConsultationPage 测试。

### Task 7: 实现 Demo Service、类型和错误映射

**Files:**
- Create: `app/src/features/demo/demo.types.ts`
- Create: `app/src/features/demo/demo.service.ts`
- Create: `app/src/features/demo/demo.errors.ts`
- Test: `app/src/features/demo/demo.service.test.ts`

**Interfaces:**
- Produces: `getDemoCapabilities`、`getDemoStatus`、`listTraces`、`getTrace`、`listBenchmarks`、`getBenchmark`。
- All functions accept optional `{signal?: AbortSignal}` and use `VITE_API_BASE`.

- [ ] 写完整 URL、query 编码、AbortSignal 和 no-store fetch 测试。
- [ ] 写 404、Demo disabled、schema mismatch、network error 和安全错误映射测试。
- [ ] 运行 focused test，确认 RED。
- [ ] 实现最小 fetch client；前端错误只显示稳定 code/message/trace ID。
- [ ] 禁止 console 输出响应体或请求内容。
- [ ] 运行 focused test，确认 GREEN。

### Task 8: 实现总览与能力矩阵

**Files:**
- Create: `app/src/pages/demo/DemoOverviewPage.tsx`
- Create: `app/src/features/demo/components/StatusCard.tsx`
- Create: `app/src/features/demo/components/CapabilityMatrix.tsx`
- Create: `app/src/features/demo/components/DemoState.tsx`
- Test: `app/src/pages/demo/DemoOverviewPage.test.tsx`

- [ ] 写 loading、ready、degraded、empty、disabled、network error 测试。
- [ ] 写 `ok=true ready=false` 必须显示“服务可用、证据未就绪”的测试。
- [ ] 写 not_exposed 能力不得显示“已实现”的测试。
- [ ] 运行 focused test，确认 RED。
- [ ] 实现响应式总览、最近 Trace/Benchmark 摘要与限制说明。
- [ ] 动态状态加 `aria-live="polite"`，状态文字不能只靠颜色。
- [ ] 运行 focused test，确认 GREEN。

### Task 9: 实现健康、Trace 和 Benchmark 页面

**Files:**
- Create: `app/src/pages/demo/DemoHealthPage.tsx`
- Create: `app/src/pages/demo/TraceListPage.tsx`
- Create: `app/src/pages/demo/TraceDetailPage.tsx`
- Create: `app/src/pages/demo/BenchmarkListPage.tsx`
- Create: `app/src/pages/demo/BenchmarkDetailPage.tsx`
- Create: `app/src/features/demo/components/TraceTimeline.tsx`
- Create: `app/src/features/demo/components/BenchmarkMetricGrid.tsx`
- Test: corresponding `*.test.tsx`

- [ ] 分页面写 loading/empty/error/404/malformed 测试。
- [ ] 写 Trace step 排序、retry、fallback、evidence count 与未知枚举测试。
- [ ] 写 fixture Banner、P50/P95、权限违规、失败案例空状态测试。
- [ ] 运行 focused tests，确认 RED。
- [ ] 实现语义化时间线、表格和指标网格；不新增图表库。
- [ ] 360px 下表格改为卡片或可访问横向滚动，不能截断关键值。
- [ ] 运行 focused tests，确认 GREEN。

### Task 10: 实现 Live Demo 安全门禁

**Files:**
- Create: `app/src/pages/demo/LiveDemoPage.tsx`
- Test: `app/src/pages/demo/LiveDemoPage.test.tsx`

- [ ] 写默认 `not_exposed`、不渲染 patient_id/user_id 输入和不发送聊天请求的测试。
- [ ] 写“开发身份不是认证、不要输入真实患者信息”和 Agent Trace 未关联说明测试。
- [ ] 检查后端是否已存在服务端生成、不可枚举、禁患者库/长期记忆/问诊落库的 demo session 契约；仅以源码和测试为证据。
- [ ] 运行 focused test，确认 RED。
- [ ] 若安全契约不存在，实现门禁空状态和返回患者页的链接，不修改 Chat API、不伪造隔离。
- [ ] 若安全契约已真实存在，复用现有 parser/service 并补 token/done/error/abort、请求编号、禁止自动重发测试；不得复制 SSE 实现。
- [ ] 无论何种状态都不持久化消息、不 console log；运行 focused test 和全部 consultation tests。

### Task 11: 响应式、可访问性和安全审查

**Files:**
- Modify: `app/src/index.css`
- Modify: Demo components as needed
- Test: `app/src/features/demo/demo-accessibility.test.tsx`

- [ ] 写 44px 点击区域、16px 正文、visible focus、aria-live、fixture 非颜色唯一表达测试。
- [ ] 写 `prefers-reduced-motion` 和 `100dvh` 样式门禁测试。
- [ ] 扫描 `dangerouslySetInnerHTML`、console、localStorage/IndexedDB 和外部占位资源域名。
- [ ] 实现移动端窄侧栏切换、表格降级和固定导航。
- [ ] 运行前端全量测试、lint、build。

### Task 12: 联调、浏览器验收与文档同步

**Files:**
- Modify: `app/README.md`
- Modify: `README.md`（仅补充 Demo 启动说明）
- Modify: `app/docs/11-工大医疗前端迁移改造设计.md`
- Modify: `app/docs/12-Agent演示诊断控制台设计与Goal.md`
- Modify: `docs/CURRENT_STATUS.md`
- Modify: `.env.example`
- Modify: `app/.env.example`

- [ ] 运行后端 focused Demo tests，再运行 `.venv\Scripts\python.exe -m pytest -q`。
- [ ] 运行 `.venv\Scripts\python.exe -m compileall -q src scripts`。
- [ ] 运行 `npm test`、`npm run lint`、`npm run build`。
- [ ] 默认关闭时读取 OpenAPI，确认无 Demo 路由；开启时确认 6 个只读 Demo GET 路由。
- [ ] 启动 `uvicorn src.main:app --port 8080` 和 `npm run dev`，浏览器检查 `/`、`/demo`、health、Trace、Benchmark、Live Demo 门禁；只有安全匿名契约存在时才做控制台真实聊天。
- [ ] 检查 360×800、768px 和桌面；检查控制台无错误和医疗文本日志。
- [ ] 若外部模型/依赖不可用，用契约级临时测试 fixture 验证 UI，但页面必须明确标识；不得把 fixture 写成真实联调。
- [ ] 更新文档的已实现/未开放/fixture/未验证项和演示脚本。
- [ ] 运行品牌、安全词、路径泄漏和文档链接扫描；`git diff --check`。
- [ ] 请求独立 code review，主代理复核 diff 和证据后才能宣称完成。

## Execution Handoff

执行时优先使用 `superpowers:subagent-driven-development`，按“后端 Demo API”“前端 Service/路由”“UI/可访问性审查”分配不重叠文件所有权；主代理负责契约、集成、真实联调、最终文档与完成声明。任何测试失败必须先用 `systematic-debugging`，任何功能/修复遵循 TDD，完成前使用 `verification-before-completion`。
