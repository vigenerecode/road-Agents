# P0-P4 改造实施记录

> 本文档记录天宫医疗 Agent 从"骨架"升级为"可控 Agentic Workflow 系统"的实际代码改动。
> 与 `07-agentic-improvement-plan.md`(方案)对应,本文是**已落地**的实施记录。
> 每一阶段都可对应到具体文件、测试和验证结果,面试时可直接指向代码行。

**最后更新:** 2026-07-11
**当前进度:** Agentic 底座 ✅ / Memory 闭环 ✅ / Knowledge ReAct 主路径 ✅ / Benchmark MVP ✅ / 规则型 Evidence Critic MVP ✅ / 独立 Critic 设计已确认
**测试总数:** 125 passed, 3 skipped(集成测试需真实 LLM/Redis/Neo4j)

---

## 目录

- [阶段总览](#阶段总览)
- [P0 链路稳定与硬伤修复](#p0-链路稳定与硬伤修复)
- [P1 Tool Registry 工具注册中心](#p1-tool-registry-工具注册中心)
- [P2 Trace/Replay 可观测性](#p2-tracereplay-可观测性)
- [P3 ReAct Tool Runner](#p3-react-tool-runner)
- [P1+P2+P3 如何接通](#p1p2p3-如何接通)
- [测试清单](#测试清单)
- [面试话术映射](#面试话术映射)
- [遗留问题与下一步](#遗留问题与下一步)

---

## 阶段总览

| 阶段 | 目标 | 状态 | 交付文件 | 测试 |
|------|------|------|----------|------|
| P0 | 链路稳定,修 3 个运行硬伤 | ✅ | config.py / nl2sql.py / prescription_review.py | test_p0_stability.py(3) |
| P1 | Tool Registry(工具契约+执行治理) | ✅ | tool_specs / tool_executor / tool_registry / tool_registry_factory | test_tool_registry.py(9) |
| P2 | Trace/Replay(结构化可观测性) | ✅ | trace_types / agent_trace / scripts/replay_trace | test_agent_trace.py(9) |
| P3 | ReAct Tool Runner(自研工具循环) | ✅ | react_prompts / react_runner / knowledge_agent 接入 | test_react_runner.py(6) |
| P4 | 规则型 Evidence Critic MVP | ✅ | evidence_critic / react_runner | test_evidence_critic.py(含集成路径) |
| P4+ | 独立 Critic Agent | 📝 设计完成 | 设计与实施计划已落盘，代码未开始 | 待实施 |
| P5 | Hybrid Retrieval | ⏸ 延期 | 当前无真实 Chroma 索引和 relevance 标签 | 不进入主线 |
| P6 | 本地依赖收敛、彻底去 Milvus | 📝 已规划 | 见 11-local-p6-p8-roadmap.md | 待实施 |
| P7 | 本地运行加固与 smoke | 📝 已规划 | 见 11-local-p6-p8-roadmap.md | 待实施 |
| P8 | 药物安全演示闭环 | 📝 已规划 | 见 11-local-p6-p8-roadmap.md | 待实施 |

**设计主线:** P1 建工具契约层 → P2 建可观测层 → P3 建自研循环,三者在 `knowledge_agent.run_knowledge_react()` 处接通。问诊主链路仍由 StateGraph 保证确定性,ReAct 只用于 Knowledge Agent 的动态工具选择。

---

## P0 链路稳定与硬伤修复

原始审计发现 3 个"运行即崩"的硬伤。本次确认均已修复,并补了回归测试。

### 硬伤 1:get_llm() 签名不匹配

- **位置:** `src/core/config.py:76-84`
- **问题:** 原 `get_llm()` 不接参数,但 report/drug/operation 三个 worker 调用 `get_llm(temperature=0.1/0.2)`,首次调用即抛 `TypeError`。
- **修复:** 函数签名改为 `get_llm(temperature: float = 0.7)`,接收 temperature 参数(当前返回模型标识字符串,temperature 暂不生效,docstring 已如实标注)。
- **遗留:** worker 侧传入的 temperature 是**静默失效**的(不崩,但配置无效)。真正要让它生效需返回 ChatModel 实例——列入后续优化,不影响当前运行。

### 硬伤 2:NL2SQL validated 未定义

- **位置:** `src/agents/knowledge/nl2sql.py`
- **问题:** 原 `search_sql()` 引用了从未定义的 `validated` 变量,成功查询后必崩 `NameError`。
- **修复:** 重构为 `_search_sql_raw_with_sql()` 统一返回 `(data, executed_sql)` 元组,`search_sql` 用 `executed_sql`(nl2sql.py:106-113)。增加 `for...else` 兜底分支,保证所有可达路径变量都先赋值。类型统一为 `SqlRawResult = list[dict] | str`。

### 硬伤 3:处方审核缺异常隔离

- **位置:** `src/agents/knowledge/prescription_review.py:192-207`
- **问题:** 原 `asyncio.gather(*tasks)` 未加 `return_exceptions=True`,任一子校验抛异常会使整份处方审核崩溃。
- **修复:** 改为 `asyncio.gather(..., return_exceptions=True)`;异常结果转为结构化 `check_error`(记录 error_type/error_message + 提示"人工复核"),单路失败不拖垮整体。用 `(check_name, coro)` 元组配对,zip 回填不错位。

### P0 验证

- 测试文件:`test/test_p0_stability.py`(3 用例,全 mock,离线可跑)
- 结果:`3 passed`
- 覆盖:get_llm 返回值、NL2SQL LIMIT 自动追加 + 已执行 SQL 回填、处方审核单路失败仍产出部分报告

---

## P1 Tool Registry 工具注册中心

**目标:** 把散落的 DocRAG / GraphRAG / NL2SQL / 处方审核函数,升级为带契约(超时/权限/重试/降级)的结构化工具层,让 Knowledge Agent 只面对工具契约而非具体实现。这是简历第 2 条("MCP-style Tool Registry")的兑现基础。

**设计策略:** 不推翻现有 5 个工具,而是在外面包一层。四层结构,自底向上:

### 交付文件(4 个)

| 文件 | 职责 |
|------|------|
| `src/agents/knowledge/tool_specs.py` | 数据结构层:ToolSpec(工具契约)+ ToolResult(统一返回) |
| `src/agents/knowledge/tool_executor.py` | 执行治理层:超时/指数退避重试/参数校验/异常隔离 |
| `src/agents/knowledge/tool_registry.py` | 注册中心:注册/查询/带 fallback 白名单降级的统一调度 |
| `src/agents/knowledge/tool_registry_factory.py` | 把现有 5 个工具封装成 ToolSpec 并注册(复用,不重写) |

### tool_specs.py — 契约与统一返回

- `ToolSpec` 字段:name / description / handler(async 执行体) / input_schema / output_schema / permission(read/write/high_risk) / timeout_seconds / max_retries / retry_backoff_base / fallback_tools。
- `required_args()` 从 input_schema 的 required 列表解析必填参数。
- `ToolResult` 字段:ok / tool_name / content / sources / error_type / error_message / latency_ms / retry_count / fallback_from。
- 提供 `ToolResult.success()` / `ToolResult.failure()` 两个类方法工厂,统一构造。
- **关键点:** 异常也转成 `ok=False` 的 ToolResult,不把原始异常抛给上层 Agent loop——这是异常隔离的基础。

### tool_executor.py — 执行治理

`ToolExecutor.execute(spec, arguments)` 永不抛异常,流程:

1. **参数校验:** 缺必填参数直接返回 `InvalidArguments` 失败,不进入执行。
2. **重试策略:** `max_attempts = 1 + (max_retries if permission != "high_risk" else 0)`——高风险工具(处方审核)强制不重试。
3. **超时控制:** `asyncio.wait_for(handler, timeout)`。
4. **超时不重试:** 超时直接返回 `Timeout` 结构化错误,不进退避循环。**这是有意设计**——超时大概率下次仍超时,立即重试只会再浪费一个 timeout 周期。
5. **指数退避:** 仅非超时异常(网络抖动/连接瞬断)才 `backoff = retry_backoff_base * (2 ** attempt)` 后重试。
6. **异常隔离:** 所有异常 catch 后转 `ToolResult.failure`。

### tool_registry.py — 注册中心 + 降级

- `register(spec)`:重名直接 raise(避免静默覆盖)。
- `dispatch(name, args)`:未注册工具直接拒绝(`UnknownTool`)→ 委托 executor 执行 → 失败且声明了 fallback_tools 时按白名单降级。
- **降级只走一层:** fallback 工具本身失败不再继续降级,避免级联失控。降级成功会在结果里标记 `fallback_from`。

### tool_registry_factory.py — 注册现有工具

`build_tool_registry(deps)` 复用 `tools.py` 的 `KnowledgeDeps` 和 `_rewrite`,注册 5 个工具:

| 工具名 | 权限 | 超时 | 重试 | 降级到 |
|--------|------|------|------|--------|
| doc_rag_search | read | 15s | 1 | graph_rag_search |
| graph_rag_search | read | 15s | 1 | doc_rag_search |
| nl2sql_query | read | 12s | 0(内部已有 LLM 重生成) | — |
| multi_channel_search | read | 20s | 0 | — |
| prescription_review | high_risk | 25s | 0 | — |

doc/graph 互为 fallback——文档查不到就转图谱、反之亦然,提升鲁棒性。

### P1 验证

- 测试文件:`test/test_tool_registry.py`(9 用例)
- 结果:`9 passed`
- 覆盖:未注册工具被拒 / 缺必填参数被拒 / 成功返回含 latency / 超时转结构化错误 / 异常隔离为 failure / 只读工具指数退避重试后成功 / 高风险工具不重试 / fallback 降级触发 / 重名注册被拒

---

## P2 Trace/Replay 可观测性

**目标:** 给 Agent 每一步工具调用/决策记录结构化事件,支持事后复盘"为什么选这个工具、参数是什么、耗时多少、是否失败、是否降级"。这是简历第 5 条("trace/replay 可观测性")的兑现。

### 交付文件(3 个)

| 文件 | 职责 |
|------|------|
| `src/agents/knowledge/trace_types.py` | 数据结构:AgentTraceEvent(单步事件)+ JSONL 序列化 |
| `src/infra/agent_trace.py` | AgentTracer:生成 trace_id、事件累积、从 ToolResult 派生字段、JSONL 落盘 |
| `scripts/replay_trace.py` | replay CLI:读 JSONL 还原轨迹(load_trace / format_trace / replay) |

### trace_types.py — 事件结构

`AgentTraceEvent` 字段:trace_id / step / node / session_id / user_id / thought / tool_name / arguments / observation_summary / latency_ms / status(ok/failed/timeout/rejected/skipped) / error_type / retry_count / fallback_from / ts。`to_dict()` 转 JSONL 友好字典(一行一事件)。

### agent_trace.py — 记录器

- `new_trace_id(prefix)`:带时间前缀,如 `20260709-kn-a1b2c3`,便于按时间排序、人读。
- `AgentTracer` 一个 trace_id 一个实例,step 自增。
- **`record()` 便捷方法:** 传入 ToolResult 可自动派生 status/latency/error/observation——和 P1 的 ToolResult 字段无缝对接。
- `_status_from_result()` 把失败结果映射为 trace 状态(Timeout→timeout,UnknownTool/InvalidArguments→rejected,其余→failed)。
- observation 超 200 字符自动截断(避免 trace 膨胀)。
- **落盘容错:** JSONL 写盘失败只 warning,不影响主流程(trace 不能拖垮业务)。
- 存储:`data/traces/{trace_id}.jsonl`,第一版本地 JSONL,后续可平滑迁 PostgreSQL/Langfuse/OpenTelemetry。

### replay_trace.py — 回放

- `load_trace(trace_id_or_path, trace_dir)`:读一条 trace 全部事件(按 step 升序),文件不存在抛 FileNotFoundError。
- `format_trace(events)`:渲染成可读多行文本(供 CLI 打印 / 测试断言),末尾附汇总统计(共 N 步 / 失败 / 降级 / 累计耗时)。
- CLI:`python scripts/replay_trace.py <trace_id>` / `--file <path>` / `--list`。

### P2 验证

- 测试文件:`test/test_agent_trace.py`(9 用例)
- 结果:`9 passed`
- 覆盖:trace_id 前缀格式 / step 自增 / 从成功结果派生 status / 从失败结果派生 status / rejected 状态映射 / observation 截断 / fallback_from 带入事件 / JSONL 落盘与回读 / JSONL 每行合法 JSON

---

## P3 ReAct Tool Runner

**目标:** 让 Knowledge Agent 从"框架内置 create_agent 黑盒循环"升级为"自研可控 ReAct 循环",完全掌控失控制。这是简历第 3 条("自研 ReAct Tool Runner + max_steps + 重复调用检测 + 失败换路由")的兑现。

**关键取舍:** 只在 Knowledge Agent 用 ReAct,**问诊主链路仍由 StateGraph 保证确定性**——安全敏感场景不能让 LLM 自由决策。

### 交付文件(2 新增 + 1 接入)

| 文件 | 职责 |
|------|------|
| `src/agents/knowledge/react_prompts.py` | strict JSON action 提示词 + 动态工具清单渲染 |
| `src/agents/knowledge/react_runner.py` | 自研 ReAct 循环 + 全部失控制 |
| `src/agents/workers/knowledge_agent.py` | 新增 `run_knowledge_react()` 接入(保留原 create_agent) |

### react_prompts.py — 约束输出

- `REACT_SYSTEM_PROMPT` 强制 LLM 每步只输出一个 JSON 对象,两种 action:`tool_call`(选工具+参数)或 `final_answer`(证据足够,给回答)。
- `{tools_desc}` 占位符运行时由 Registry 动态注入工具清单——LLM 只能选已注册工具。
- 决策原则写死在 prompt:不编造工具、不自造 observation、不重复调用、SQL 被拦截不得改写绕过、无证据如实告知。

### react_runner.py — 自研循环 + 失控制

`ReActToolRunner.run(question)` 核心循环(`for step in range(1, max_steps+1)`):

1. `_decide()` 调 LLM 生成 action,`_parse_action()` 提取 JSON(容忍 markdown 代码块包裹)。
2. **解析失败** → 记 trace + 终止(stop_reason=`parse_error`),避免死循环。
3. **final_answer** → 记 trace + 返回。
4. **tool_call** 分三道闸:
   - **未注册工具** → 回填 observation 让模型换工具(status=`rejected`),不崩。
   - **重复调用检测** → `(tool_name, args_key)` 已见过则阻断(status=`skipped`),回填提示换工具/换问法。
   - 通过 → `registry.dispatch()` 执行(走 P1 的超时/重试/降级/异常隔离)+ 记 trace。
5. **步数耗尽** → `_force_summary()` 让 LLM 基于已有 observation 强制收尾(stop_reason=`max_steps`)。

失控制清单(简历第 3 条逐字兑现):
- `max_steps=4` 步数上限(react_runner.py 循环)
- 同工具+同参数重复调用检测(seen_calls 集合)
- 未注册工具拒绝
- 工具失败回填 observation → 模型换路由
- SQL 安全拒绝不允许绕过(prompt 约束 + dispatch 结果不含绕过路径)
- 解析失败 / 未知 action 终止兜底

`ReActResult` 返回:answer / steps / stop_reason / trace_id / tool_calls(依次调用的工具名,便于评估工具选择)。

### knowledge_agent.py — 三层接通

新增 `run_knowledge_react(question, db_session, user_id, role, ...)`:
- 用 `_build_deps()` 造 KnowledgeDeps
- `build_tool_registry(deps)` 建 P1 Registry
- `AgentTracer(...)` 建 P2 记录器
- `ReActToolRunner(llm, registry, tracer=...)` 建 P3 循环
- 保留原 `create_agent` 路径不动,两者并存可切换。

### P3 验证

- 测试文件:`test/test_react_runner.py`(6 用例,FakeLLM 驱动)
- 结果:`6 passed`
- 覆盖:工具调用→final / 未注册工具拒绝后恢复 / 重复调用阻断 / max_steps 强制收尾 / 解析失败终止 / 工具失败后换路恢复

---

## P1+P2+P3 如何接通

三层不是孤立的,在 `run_knowledge_react()` 处组装成一条链:

```
用户问题
  → ReActToolRunner.run()                    [P3 自研循环]
      → LLM 生成 action(strict JSON)         [P3 react_prompts]
      → registry.dispatch(tool, args)         [P1 注册中心]
          → executor.execute(spec, args)      [P1 超时/重试/降级/隔离]
              → spec.handler() 复用现有检索    [tools.py 原逻辑]
          → 失败则 fallback 白名单降级         [P1]
      → tracer.record(result)                 [P2 每步落 JSONL]
      → 判断 final_answer / 继续 / 强制收尾    [P3 失控制]
  → ReActResult(answer, trace_id, tool_calls)
```

**数据流的关键衔接点:**
- P1 的 `ToolResult`(ok/latency/error_type/retry_count/fallback_from)→ P2 的 `tracer.record(result=...)` 直接派生事件字段,零转换。
- P3 每决策一步、每执行一次工具,都调 P2 记一条 trace,跑完可用 `replay_trace.py` 完整回放。
- P3 的 `dispatch` 全部走 P1,所以超时/重试/降级/异常隔离对 ReAct 循环透明——Runner 只需处理 `ok=True/False`。

**面试价值:** 这条链把简历第 2(Registry)、第 3(ReAct)、第 5(trace)三条串成一个可演示的整体,不是三个独立名词。

---

## 测试清单

最新全量：`125 passed, 3 skipped, 1 warning`。3 个 skipped 为需真实 LLM/Redis/Neo4j 的集成测试；warning 为 `langchain-community` 维护状态提示。

| 测试文件 | 用例数 | 覆盖 |
|----------|--------|------|
| `test_p0_stability.py` | 3 | P0 三个 bug 回归 |
| `test_tool_registry.py` | 9 | P1 契约/执行/降级 |
| `test_agent_trace.py` | 9 | P2 事件/派生/落盘/回放 |
| `test_react_runner.py` | 6 | P3 循环失控制 |
| `test_vector_store.py` 等 | 4 | Chroma 向量后端(既有) |
| `test_benchmark_*.py` | 40 | Benchmark 契约、指标、runner 和 CLI |
| `test_evidence_critic.py` | 5 | 规则 Critic 与继续检索/降级集成 |

运行:`.venv/Scripts/python.exe -m pytest test/ -v`

**过程诚实说明:** P1-P3 的实现顺序是"先写生产代码、后补测试",不符合 superpowers TDD 铁律(未先看测试失败)。测试均为事后补齐、全绿。这是需要向面试官如实说明的过程瑕疵——代码质量与测试覆盖到位,但非严格 red-green-refactor。

---

## 面试话术映射

| 简历主张 | 对应代码 | 追问时指向 |
|----------|----------|------------|
| MCP-style Tool Registry,统一 schema/权限/超时/重试/降级 | tool_specs / tool_executor / tool_registry | ToolSpec 字段 + executor.execute 流程 |
| 自研 ReAct Runner,max_steps/重复调用检测/失败换路由 | react_runner.py | 循环体 + seen_calls 去重 + 三道闸 |
| trace/replay 可观测性 | agent_trace.py + replay_trace.py | AgentTraceEvent 字段 + JSONL 落盘 |
| 指数退避重试 | tool_executor.py | backoff = base * 2**attempt(仅非超时异常) |
| fallback 降级 | tool_registry.dispatch | fallback_tools 白名单 + 只走一层 |

**注意:** "MCP-style" 是"为将来接 MCP 预留",不是已实现 MCP Server——被追问时须如实说"当前是 Tool Registry,ToolSpec 可平滑映射成 MCP tools/list 与 tools/call"。

---

## 独立 Code Review 与修复(TDD 补做)

按 superpowers `requesting-code-review` 规范,dispatch 独立 reviewer 审查 P1-P3(实跑 24 测试 + 通读全部文件)。结论 **With fixes**。以下问题均已用**严格 TDD(先红后绿)**修复,弥补前期 tests-after 的过程违规。

### 🔴 Critical:NL2SQL PII 正则可绕过(隐私泄露)

- **位置:** `src/agents/knowledge/nl2sql.py:18-40`
- **问题:** 原正则 `patients...(phone|id_card)` 要求表名在前、字段在后。`SELECT p.phone FROM patients p`(字段在前)可绕过 → 手机号/身份证泄露。实测原正则连 `SELECT phone FROM patients` 都拦不住。
- **修复:** 改语义级校验——触及 `patients` 表 **且**(引用 phone/id_card 列 **或** 用 `SELECT *`/`p.*` 取全列)即拦,不依赖字段/表名顺序。合法查询(`COUNT(*)`、非患者表)正常放行。
- **测试:** `test/test_nl2sql_security.py`(7 用例)——4 类绕过写法全拦、2 类合法查询放行、非 SELECT 回归保护。

### 🟠 Important 1:permission 字段不做访问控制(越权)

- **位置:** `tool_specs.py` + `tool_registry_factory.py`
- **问题:** `permission` 只控制"是否重试",不做角色鉴权。`role="patient"` 时 ReAct 仍把 nl2sql(运营/收入)和处方审核暴露给模型。
- **修复:** ToolSpec 加 `allowed_roles` 字段;factory 用 `reg()` 辅助函数按 `deps.role` 过滤注册。patient 只见文档/图谱/融合,doctor 见处方,operator 见 nl2sql,admin 全见。
- **测试:** `test/test_tool_role_filter.py`(6 用例)。

### 🟠 Important 2:answer 类型 + run() 无顶层兜底(可被 LLM 打崩)

- **位置:** `react_runner.py`
- **问题:** LLM 把 answer 输出成非字符串时 `.strip()` 抛 AttributeError;`run()` 无 try/except,LLM 调用异常直接 500。假 LLM 测试永远给字符串所以测不出——tests-after 盲点。
- **修复:** answer 用 `str(action.get("answer") or "")` 包裹;`run()` 拆出 `_run_inner`,外层包 try/except 转 `stop_reason="error"` 安全兜底。
- **测试:** `test/test_react_robustness.py`(3 用例)。

### 已处理的 Important/Minor

- **Important:sources 死字段** → 删除(executor 从不传、runner 从不读,保留会误导)。
- **Minor:`lstrip("json")`** → 改 `removeprefix("json")`(原写法按字符集去除,会误删)。

### 修复后测试

- 当时全量:**47 passed / 3 skipped**(修复前 31,新增 16 个安全/健壮性测试)；当前最新总数见文档顶部。
- 意义:简历第 5 条"SQL 安全防线"从"一演示就穿"变为"真能扛"——现场写 `SELECT p.phone FROM patients p` 会被拦且有测试证明。

### 待办(不阻断)

- Minor:force_summary 复用 JSON prompt(收尾应换自然语言 prompt);trace 不存 answer 文本(replay 看不到最终回答);`_build_deps` 每次重建 LLM/driver。

---

## 遗留问题与下一步

**遗留:**
- worker 侧 temperature 静默失效(不崩,但配置无效)——需 get_llm 返回 ChatModel 实例才生效。
- Knowledge Worker 已默认接入 ReAct；framework 只作为显式配置回滚模式。
- ListNamespaces 在 ChromaStore 仍是空桩(既有简化点)。

**下一步:** 先实施 P4 的 EvidencePacket、统一规则门禁和离线/shadow Critic；P5 Hybrid Retrieval 延期。随后进入 P6 去 Milvus、P7 本地运行加固和 P8 药物安全演示。没有真实数据和版本化报告前仍不写提升百分比。

## 2026-07-10 P1 Memory 闭环补充

- commit：`8ece187 feat(memory): complete recall loop with temporal decay`。
- `node_load_context` 已从 Chroma 按原始 user namespace 召回，不再保留只写不读的 TODO。
- 召回默认 `limit=5`、最低 cosine score `0.60`，均可通过环境变量调整。
- 高置信、非强制结束的问诊结论标记为 `episodic`；180 天指数半衰。
- Supervisor 主动保存的长期事实标记为 `semantic`，默认不衰减。
- 同疾病多条记忆取最大有效 bonus，不累加；新记忆最高仍为 `+0.10`。
- 保留原始字符串账号 ID 作为 namespace，PostgreSQL patient_id 只在数据库边界转换。
- 兼容旧 Redis 数字 ID、旧字符串记忆，并跳过 NaN 时间戳或非法 confidence 的损坏记录。
- Memory 专项：`21 passed`；全量：`68 passed, 3 skipped, 1 warning`。

**独立 code-review:** 已完成并补入上文(见"独立 Code Review 与修复"章节),Critical+Important 全部修复,新增 16 个测试。

## 2026-07-10 P2 Knowledge ReAct 主路径补充

- 配置：`KNOWLEDGE_AGENT_MODE=react|framework`，默认 `react`；`KNOWLEDGE_REACT_MAX_STEPS=4`。
- 入口：`call_knowledge_agent` 从注入式 `ToolRuntime[UserContext]` 读取 user/session/role，调用 `answer_knowledge_question()`。
- 路由：API 仍先经过 Supervisor；只有 Knowledge Worker 默认进入自研 Runner，不绕过 Supervisor。
- 回滚：只做显式 framework 回滚，不在同一请求内自动双执行，避免副作用、成本和延迟翻倍。
- 权限：framework tools 和 Registry 共用角色策略；patient 看不到 SQL 和处方工具。
- 上下文：非流式 `ainvoke` 与 SSE `astream` 都传入默认 patient 上下文。
- Trace：ReAct 首事件记录 `runner_start / mode=react`。
- 可用性：根路径 `/` 返回 API 服务发现 JSON，`/health` 和 `/docs` 可直接访问。
- TDD：补 trace 红灯测试后实现；审查发现 SSE 漏传 context，再以红绿测试修复；根路径 404 同样先红后绿。
- 验证：P2 专项 `17 passed`，Memory 专项 `21 passed`，全量 `80 passed, 3 skipped, 1 warning`，`compileall` 通过。
- 启动：Python `3.11.9` 下 Uvicorn 启动成功；Docker Desktop 未启动时 MinIO/Neo4j 不可用，启动探测约等待 30 秒后降级。

## 2026-07-11 P3 Benchmark MVP

- 12 条版本化 fixture，覆盖五类 Registry 工具、角色拒绝、timeout 和 fallback。
- 纯离线指标：工具 precision/recall/F1、权限违规、重复调用、Agent 成功/超时/fallback、P50/P95、规则合规。
- 无检索标签时明确输出 `not_evaluated`。
- 报告强制标记 `FIXTURE ONLY - NOT A SYSTEM BASELINE`，不能写成真实质量提升。
- 命令：`.\.venv\Scripts\python.exe scripts\run_benchmark.py --dataset evals\datasets\knowledge_mvp_v1.jsonl --results evals\fixtures\knowledge_mvp_demo_results.jsonl --output-dir data\benchmarks --run-id mvp-fixture`。
- 验证：Benchmark `40 passed`；全量 `120 passed, 3 skipped, 1 warning`。

## 2026-07-11 P4 Evidence Critic MVP

- 规则动作固定为 `finalize`、`retrieve_more`、`safe_fallback`，不调用第二个 LLM。
- 成功工具且内容非空才算可用证据；失败后有替代工具则继续检索，无替代则安全降级。
- Critic 决策写入 trace，便于回放为什么继续检索或拒绝回答。
- 唯一工具失败后的 stop_reason 改为 `insufficient_evidence`。
- commit：`cc47f54`；相关测试 `14 passed`；全量 `125 passed, 3 skipped, 1 warning`。
- 限制：无工具 direct final 和 max_steps force_summary 暂未纳入 Critic；尚不是 claim-to-source 事实核验。

## 2026-07-11 P4 独立 Critic Agent 决策

### 本次只完成设计，没有修改生产代码

已确认采用双层方案：

1. 确定性 Evidence/Safety Gate 始终运行，处理权限、空证据、工具失败、引用有效性和高风险硬规则。
2. 独立 Critic 先进入离线 Benchmark 和 shadow 模式，只对用药、急症、诊断倾向等高风险回答在线强制。
3. Critic 只返回 `finalize/retrieve_more/safe_fallback/human_review`，不直接改写答案，不自主调用工具。
4. 单次请求最多调用 Critic 一次，最多追加一次检索；补检索后必须结束。
5. 高风险 Critic 超时、异常或非法输出采用 fail-closed。

本地审计还确认：

- 当前规则 Critic 只根据工具计数和非空结果做判断。
- `hallucination_check.py` 是另一套未测试的 LLM 检查，并且异常时错误地 fail-open。
- 当前 ToolResult 缺少稳定 source ID 和原始证据，独立 Critic 的首要前置工作是建立 EvidencePacket。

详细设计：

- `docs/superpowers/specs/2026-07-11-independent-critic-agent-design.md`
- `docs/superpowers/plans/2026-07-11-independent-critic-agent.md`

## 2026-07-11 P5-P8 路线调整

### P5 Hybrid Retrieval

状态改为延期。当前 Chroma 无真实 knowledge collection，Benchmark 无 relevance 标签；继续实现 BM25/RRF 只能证明代码存在，不能证明检索收益。

### P6 本地依赖收敛

- Python 固定 3.11。
- Chroma 成为唯一向量后端。
- 删除 `pymilvus`、Milvus 配置、Milvus client/store、etcd、Attu 和 compose 服务。
- `milvus_doc_id` 迁移为后端中性的 `vector_doc_id`，或在证明无调用方后删除。
- MinIO 和 Neo4j 只作为可选 profile，不属于最小启动条件。
- 不建设 GitHub Actions。

### P7 本地运行加固

- minimal 模式不要求 Docker。
- 可选依赖检查按开关执行，单项超时有界。
- API 不向客户端返回完整 traceback。
- 增加 setup/start/stop/smoke/verify PowerShell 脚本。
- 固定 success、fallback、insufficient_evidence 三条脱敏 trace。

### P8 药物安全演示闭环

- 不补前端。
- 用 fixture-first CLI 串起药物问题、工具证据、Critic、trace 和 Benchmark。
- 固定覆盖有依据、无证据、高风险个体化建议和来源冲突四类案例。
- live 模式依赖真实模型和服务时必须明确标记，不能用 fixture 冒充。

详细路线：`docs/resume-interview/11-local-p6-p8-roadmap.md`。
详细实施计划：`docs/superpowers/plans/2026-07-11-local-p6-p8.md`。
