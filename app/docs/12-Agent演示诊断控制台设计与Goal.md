# 工大医疗 Agent 演示诊断控制台：落地设计与 `/goal` 指令

> 状态：已实现并完成本地测试、构建、联调与浏览器验收  
> 日期：2026-07-11  
> 适用范围：同一套 React/Vite Web 工程中的独立 `/demo` 控制台，不是原生 App，不是第二套前端工程  
> 完整设计：`docs/superpowers/specs/2026-07-11-agent-demo-console-design.md`  
> 实施计划：`docs/superpowers/plans/2026-07-11-agent-demo-console.md`

> 事实边界（2026-07-12）：Demo API/UI 默认关闭且不应暴露公网；Live 固定为 `not_exposed`；Benchmark fixture 不代表生产质量；浏览器 Trace 验收使用脱敏契约 fixture，不是真实模型 Trace；当前没有安全匿名 Demo Session，因此控制台没有发送 Chat。

## 1. 落地结论

采用方案 C：保留 `/` 的患者问诊页，新增独立的“工大医疗 Agent 工程演示台”。控制台用于面试演示和本地开发诊断，展示服务健康、依赖 readiness、脱敏 Agent Trace、离线 Benchmark 和能力边界。

这是纯 Web 前端能力。为了让浏览器真实读取目前仅存在于服务端文件系统的 Trace/Benchmark，允许在后端增加浏览器展示所必需的薄只读 Demo API；不得借机改造 Agent 主链路或建设运维平台。

## 2. 推荐实现顺序

1. Demo API 环境门禁和稳定 schema。
2. Trace/Benchmark 安全读取和测试。
3. Web Router、`/demo` 布局和 Service。
4. 总览、健康、Trace、Benchmark 页面。
5. 建立 Live Demo 安全门禁；只有后端安全匿名契约真实存在时才复用现有 SSE。
6. 响应式、无障碍、安全扫描。
7. 真实启动、浏览器联调和文档同步。

## 3. 可直接复制的 `/goal` 指令

```text
/goal

基于当前仓库事实、app/docs/11-工大医疗前端迁移改造设计.md、app/docs/12-Agent演示诊断控制台设计与Goal.md、docs/superpowers/specs/2026-07-11-agent-demo-console-design.md 和 docs/superpowers/plans/2026-07-11-agent-demo-console.md，持续实现并完整验证“工大医疗 Agent 演示诊断控制台”。不要只停留在方案、脚手架、静态页面或 Mock；完成实现、测试、真实启动、前后端联调、浏览器验收和文档同步后再结束。

一、执行方式
1. 开始前完整阅读根 AGENTS.md、上述四份设计/计划文档、docs/CURRENT_STATUS.md、app/package.json、app/src/App.tsx、app/src/pages/patient/ConsultationPage.tsx、现有 consultation Service/SSE parser，以及 src/main.py、src/core/config.py、src/api/routers/chat.py、src/infra/agent_trace.py、scripts/replay_trace.py、src/evaluation/ 和 scripts/run_benchmark.py。以当前代码、OpenAPI 和测试事实为准；文档冲突时先修正文档事实，不照抄过期结论。
2. 先使用 brainstorming 核对设计边界；设计已确定为“同一 Vite Web 工程中的独立 /demo 控制台 + 默认关闭的薄只读 Demo API”，除非源码出现明确阻断，不再扩大为完整运维平台或第二套工程。
3. 使用 writing-plans 核对现有实施计划；执行使用 subagent-driven-development 或 executing-plans。功能与 Bug 全程 TDD，先观察相关失败测试 RED，再做最小实现到 GREEN；遇到异常先用 systematic-debugging；每个阶段完成后做 code review；最终声明前使用 verification-before-completion。
4. 可使用子代理并行只读审计或处理文件所有权不重叠的任务：A 负责后端 Demo API 与 pytest，B 负责前端 Service/路由与 Vitest，C 负责 UI/移动端/无障碍审查。主代理必须亲自审阅实际 diff、契约和测试结果，不能直接相信子代理总结。
5. 主要产品修改范围是 app/。后端只允许新增让浏览器读取现有健康、Trace 和 Benchmark 所必需的薄只读 Demo API，不得扩展或重构 Agent、问诊、RAG、Critic、Memory、患者模型或 Benchmark 计算逻辑。
6. 保留所有用户已有修改，不删除旧文件或目录，不做无关重构或全局格式化；旧后台只从新路由和构建引用中隔离。不要自动提交、push、建分支、建 PR 或发布。

二、产品与品牌
1. 患者端 `/` 保持“工大医疗智能问诊”，继续提供真实 POST SSE 问诊、停止、健康状态、免责声明和急症提示。
2. 新控制台标题使用“工大医疗 Agent 工程演示台”或“工大医疗运行诊断”，必须常驻显示“开发/面试演示，非患者服务”。“工大医疗”只是项目展示品牌，不得虚构大学、医院、临床认证、合作关系或官方背书。
3. 控制台是浏览器 Web 页面，不实现 Electron、React Native、Flutter、原生移动端或第二套前端工程。
4. 不复活旧 Agent/Model/Prompt/Tool/System 管理后台，不接旧 Mock Service，不把旧硬编码 Agent 监控页当真实数据。

三、路由与隔离
1. 建立 React Router：
   - `/`：现有患者问诊页；
   - `/demo`：演示总览；
   - `/demo/live`：聊天能力门禁；只有安全匿名演示契约存在时才开放真实联调；
   - `/demo/health`：API 与依赖健康；
   - `/demo/traces`：Trace 列表；
   - `/demo/traces/:traceId`：Trace 时间线；
   - `/demo/benchmarks`：Benchmark 列表；
   - `/demo/benchmarks/:runId`：Benchmark 详情。
2. Demo 页面全部 lazy load，患者首屏不能打入完整控制台代码。使用新的最小 DemoLayout，不复用 DashboardLayout、AuthGuard 或旧后台导航。
3. `VITE_ENABLE_DEMO_UI=false` 为默认值；关闭时不注册或明确显示不可用页。生产患者首页不得出现显眼的开发控制台入口。
4. 确保深链刷新方案在本地 Vite 和文档说明中明确；若使用 BrowserRouter，记录部署需要 SPA fallback；不要为了规避配置改用不一致的假路由。

四、只读 Demo API
1. 在 Settings 增加：
   - `ENABLE_DEMO_API: bool = False`；
   - `DEMO_TRACE_DIR: str = "data/traces"`；
   - `DEMO_BENCHMARK_DIR: str = "data/benchmarks"`；
   - 有上下界的 `DEMO_MAX_LIST_ITEMS` 和单文件大小限制。
2. 只有 `ENABLE_DEMO_API=true` 时注册 `/api/v1/demo` Router；默认 OpenAPI 中不出现 Demo 路由。
3. 只实现 GET：
   - `/api/v1/demo/capabilities`；
   - `/api/v1/demo/status`；
   - `/api/v1/demo/traces`；
   - `/api/v1/demo/traces/{trace_id}`；
   - `/api/v1/demo/benchmarks`；
   - `/api/v1/demo/benchmarks/{run_id}`。
4. 不实现写入、删除、重放、故障注入、运行 Benchmark、修改配置或下载原始文件。
5. 所有响应使用稳定 Pydantic schema、`schema_version`、`generated_at`、API `trace_id`、`Cache-Control: no-store` 和现有 `X-Trace-ID`。
6. Trace ID 必须经过现有 sanitize；run ID 只允许安全字符和固定长度。Path.resolve 后验证目标仍位于配置根目录，拒绝 `..`、斜杠、反斜杠、绝对路径、符号链接越界、超大文件和非目标后缀。
7. Trace 逐行读取并调用现有 `sanitize_trace_event`，只返回 v2 白名单：trace_id、step、node、schema_version、tool_name、latency_ms、status、error_type、retry_count、fallback_from、evidence_count、event_code、ts。
8. Benchmark 报告必须 schema 校验后映射；不直接透传任意 JSON。不得返回 case query、answer、患者文本、document content、本地路径或原始异常。`null/not_evaluated` 在前端显示“未评估”，不能显示为 0。
9. 所有 API 错误沿用稳定 `{code,message,trace_id}`，不得泄露 traceback、异常 message、数据库地址、密钥或路径。

五、控制台页面
1. `/demo` 总览顺序：非患者服务标识 → LIVE/FIXTURE/DISABLED 数据来源 → API/依赖/证据 readiness → 能力矩阵 → 最近 Trace → 最近 Benchmark → 当前限制。
2. 健康页明确区分：API online、dependency ok、vector heartbeat ok、evidence ready。`ok=true, ready=false` 必须显示“服务可用但证据未就绪”，不能显示为全绿。
3. Trace 列表展示 ID、开始时间、状态、步数、总耗时、工具次数、fallback 和 evidence count。详情使用纵向 `<ol>` 时间线，主标签中文、技术枚举作为次级文本；不展示 thought、prompt、患者原文、工具参数或 observation。
4. Benchmark 展示运行类型、dataset version、coverage、complete run、工具 precision/recall/F1、权限违规、重复调用、Recall@K、MRR、context precision、成功/失败/timeout/fallback、步数、P50/P95 和规则通过率。只展示报告中真实存在的字段。当前 mvp-fixture 是 12 条手工 observation，retrieval 为 not_evaluated 且存在失败 case；rule_compliance 只是规则/关键词检查，禁止改名为模型准确率、医疗安全分或系统性能基线。
5. `run_kind=fixture` 时在首个关键视区常驻：“演示 Fixture：用于验证评测链路，不代表生产模型或医疗系统质量。”
6. 当前 Chat API 信任浏览器传入的 user_id/patient_id，可能加载患者上下文、读写长期记忆或保存问诊状态，不是认证契约。Live Demo 默认必须为 not_exposed：不提供 user_id/patient_id 输入，不发送聊天请求，并说明“开发身份不等于认证”。只有后端已有服务端生成、不可枚举、与患者库/长期记忆/问诊落库隔离的 demo session 契约时，才允许复用 consultation.service/SSE parser 展示 token/done/error/abort 和 API 请求编号；不得仅靠前端随机 ID 宣称安全隔离。
7. 能力矩阵由后端返回 available/degraded/unavailable/not_exposed/planned；结构化问诊阶段、症状、风险、来源、患者历史、档案和认证当前必须为 not_exposed，不得伪实现。

六、隐私与医疗安全
1. 不把患者自由文本、症状、回答、Trace 或报告写入 localStorage、sessionStorage、IndexedDB、console、前端埋点或错误上报。现有匿名 user/session ID 只是开发会话标识，不构成认证或授权；控制台不得允许用户指定 patient_id 或猜测其他 user_id。
2. 不展示疾病置信度、确诊结论或不存在的来源。依赖成功、Trace 完成、Critic finalize 或 Benchmark 分数均不能解释为医疗结论正确。
3. 不使用 dangerouslySetInnerHTML；不渲染原始 Markdown/HTML。外部链接若未来出现，必须安全处理。
4. 患者页的免责声明和急症静态兜底不得因控制台改造而弱化或移除。
5. Demo API 默认关闭；即使开启也只用于可信本地开发环境。README 必须说明不要暴露到公网。

七、视觉与可访问性
1. 桌面使用 216–240px 克制侧栏和最大约 1280px 主内容；Trace 为时间线主区 + 摘要侧栏；Benchmark 使用关键指标行 + 分组详情，不堆无意义卡片。
2. 360px 下侧栏改抽屉，所有内容单列，表格转可展开列表或可访问横向滚动；无非预期横向溢出。
3. 正文至少 16px，点击区域至少 44×44px，使用 100dvh；状态必须有图标和文字，不只依赖颜色。
4. 使用 header/nav/main、跳转主内容链接、连续标题层级、真实链接和 aria-current。Trace 使用 ol，表格包含 caption/th；动态状态 aria-live，错误 role=alert。
5. 键盘完成导航、打开详情、复制 ID、关闭抽屉；焦点正确返回；支持 200% 缩放和 prefers-reduced-motion。
6. 不引入 3D、粒子、视差、自动播放或与工程诊断无关的动画；不新增大型图表库，优先 CSS、SVG、表格和文本。

八、TDD 与测试
1. 后端测试：默认关闭、开启注册、OpenAPI、只读方法、分页、排序、limit、非法 ID、路径穿越、符号链接、超大文件、损坏 JSONL/JSON、旧 Trace 净化、Benchmark schema、fixture 标识、allowlist、canary 泄漏、no-store、稳定错误和现有安全测试回归。
2. 前端测试：路由隔离和 feature flag、Service URL/schema/AbortSignal/错误映射、总览 loading/empty/degraded/disabled/error、健康 ready 语义、Trace timeline、Benchmark fixture/not_evaluated、Live 默认门禁与禁止 client-supplied 身份、无本地持久化和 console 泄漏；安全 demo session 契约真实存在后再增加 Live SSE/停止/网络失败/API 请求编号测试。
3. 所有页面覆盖 loading、empty、error、404、malformed、disabled、degraded。不能用一份 fixture 填满所有空状态。
4. 如果测试失败，先复现并定位根因，不得删除测试或降低断言掩盖问题。

九、分阶段验收
1. Gate/API 阶段：focused pytest 通过；默认 OpenAPI 无 Demo 路由，开启后只有 6 个 Demo GET。
2. Trace/Benchmark 阶段：安全读取、路径攻击、损坏文件、schema、canary 测试通过；既有 Trace/Benchmark 测试不回归。
3. Router/Service 阶段：`/` 患者测试全部通过，`/demo` 按 flag 工作，Demo chunk lazy load。
4. UI 阶段：组件测试、360px、键盘、reduced motion、200% 缩放和所有状态通过。
5. 联调阶段：实际启动 8080 后端与 Vite，浏览器访问 `/`、`/demo`、health、Trace、Benchmark、Live Demo 门禁；检查 Network 只访问允许 API，console 无 error/warn，不出现患者文本或原始错误。没有安全匿名 demo session 契约时，不得从控制台发送真实聊天。
6. 全量命令：
   - `.venv\Scripts\python.exe -m pytest -q`；
   - `.venv\Scripts\python.exe -m compileall -q src scripts`；
   - `cd app && npm test`；
   - `npm run lint`；
   - `npm run build`；
   - `git diff --check`。
7. 外部模型或依赖不可用时，可以使用契约级临时 fixture 验证前端状态，但必须准确记录为“契约验证，未完成真实模型联调”；不得伪造联调成功。

十、文档与最终交付
1. 同步更新 app/README.md、根 README.md、app/.env.example、根 .env.example、app/docs/11、app/docs/12、docs/CURRENT_STATUS.md，以及实际实施计划的进度状态。
2. 旧 app/docs/00-10 是遗留管理后台说明，至少在索引/顶部明确标为 legacy，不得让面试官误认为当前路由或已实现能力；不删除这些文件。
3. 最终交付必须列出：实现功能、修改/新增文件、实际测试输出、OpenAPI 证据、真实启动与浏览器证据、Demo API 默认关闭证据、fixture/未开放能力、剩余契约缺口和未覆盖风险。
4. 在完成全部验证前不得宣称完成。最终由主代理亲自审核 diff、测试和浏览器结果；子代理结论只能作为参考。
```

## 4. 关键决策记录

- 路由使用 `/demo`，避免“diagnostics”被误解为临床诊断；页面副标题明确“工程运行诊断”。
- 首期不提供“运行 Benchmark”和“重放 Trace”按钮，减少写操作和演示不稳定性。
- Live Demo 默认不发送聊天；只有后端提供安全匿名隔离契约后才开放真实聊天，Trace 关联仍必须等待稳定关联 ID，当前不猜测。
- Demo API 是前端展示适配层，不是后端产品扩展；默认关闭是硬门禁。

## 5. 2026-07-12 实施结果与验收证据

### 5.1 已实现范围

- 后端通过 `ENABLE_DEMO_API=true` 才注册 6 个只读 GET：capabilities、status、Trace 列表/详情、Benchmark 列表/详情；默认 OpenAPI 不包含任何 Demo 路由。
- Trace 与 Benchmark 文件读取均经过安全 ID、根目录约束、大小上限、schema/allowlist、损坏输入和稳定错误处理；响应使用 `no-store`，不会返回患者原文、prompt、thought、工具参数、observation、异常原文或本地路径。
- 前端通过精确的 `VITE_ENABLE_DEMO_UI=true` 才注册 `/demo`；关闭时深链进入全局 404。DemoLayout、页面与 Service 均采用独立 lazy chunk，不进入患者首屏业务路径。
- `/demo`、`/demo/health`、Trace 列表/详情、Benchmark 列表/详情以及 `/demo/live` 安全门禁均已落地，覆盖 loading、empty、error、degraded、404 和不可用状态。
- Live 页面固定为 `not_exposed`，不显示身份或医疗输入、不调用 Chat、不读写 Web Storage，并明确开发身份不等于认证、不要输入真实患者信息。
- 移动抽屉、Escape 与焦点返回、焦点循环、44px 点击区、16px 正文、`100dvh`、reduced motion、横向表格降级和 200% reflow 已完成。

### 5.2 自动化验证

- 后端 Demo focused：57 passed，2 skipped。
- 后端最终全量：752 passed，5 skipped，1 warning。
- Python `compileall`：通过。
- 前端最新全量：16 个测试文件、95 项测试通过；ESLint 通过；Vite production build 通过。
- 默认 OpenAPI：无 Demo 路由；开启后：精确 6 个 Demo GET 路由。
- 独立后端审查、前端 Service/Trace Header 审查均为 Critical 0、Important 0；UI/安全复审提出的 Fast Refresh lint 问题已通过拆分 `DemoHydrateFallback` 修复并复验。

> 最终工作区复验说明：验证期间共享工作区曾有独立 Critic/ReAct 改动导致短暂契约冲突；本 Goal 未越界修改 Agent 主链路。该独立任务收敛后重新执行完整验证，最终结果为 752 passed、5 skipped、1 warning；原 `test_non_string_answer_does_not_crash` 已通过。Demo focused 仍为 57 passed、2 skipped，前端 95 项、lint、build 全绿。

### 5.3 真实启动与浏览器验收

- 8080 后端、5173 Demo 开启前端与 5174 Demo 关闭前端均完成实际启动检查。
- `/` 在 360×800 下无根级横向溢出，保留输入、急症 120 提示和医疗免责声明。
- `/demo/live` 深链刷新成功，显示 `not_exposed`，无输入框，Network 中无 Chat/health API 请求。
- `/demo/health` 与真实后端联调，正确显示 API 可用但依赖 degraded；向量库 `ok=true, ready=false` 显示为“服务可用、证据未就绪”。真实依赖探测受多个超时影响，本地约需 40–50 秒。
- Benchmark 页面读取仓库 `mvp-fixture`，首屏明确标注其不代表生产质量；当前后端报告没有 failure aggregate，前端不从 failure cases 自行汇总。
- Trace 页面使用 `.vite/demo-runtime` 下的脱敏契约 fixture 验证列表、时间线和复制行为；这不是一次真实模型 Trace 联调。
- 360×800、768×900 和等效 200% reflow 均无根级横向溢出；抽屉 Escape 后焦点返回；应用 Console 无 warning/error。
- 默认关闭的 5174 实例访问 `/demo` 进入全局“页面不存在”，证明前端门禁不是仅隐藏导航。

### 5.4 保留边界与后端契约缺口

- 当前 Chat API 接受客户端提供的 `user_id/patient_id`，没有服务端生成、不可枚举并隔离患者库/长期记忆/问诊落库的 Demo Session；因此控制台未发送 Chat，也未验证 Live Trace 关联。
- 当前只有工程 Trace/Benchmark/健康证据；不能把依赖 ready、Trace complete、规则通过率或 Benchmark 分数解释为医疗结论正确。
- Benchmark 详情没有后端聚合 failure 指标；若未来需要，应由评测产物增加稳定字段，而不是前端猜算。
- status 复用真实 `/health/deps` 依赖检查，本地外部服务不可用时约 40–50 秒才返回；未来若需要更快演示，应在后端定义有明确新鲜度和缓存语义的只读快照契约。
- Demo API/UI 只适合可信本地或受控开发环境。默认关闭不是认证边界，开启后仍不得直接暴露公网。
