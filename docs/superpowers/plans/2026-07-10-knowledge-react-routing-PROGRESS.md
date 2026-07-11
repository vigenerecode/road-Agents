# Knowledge ReAct 主路径执行记录

## 结论

P2 已完成。聊天请求仍先经过 Supervisor；当 Supervisor 选择 `call_knowledge_agent` 时，Knowledge Worker 默认执行自研 ReAct Runner。通过 `KNOWLEDGE_AGENT_MODE=framework` 可以显式回滚到 LangChain `create_agent`。

没有做“ReAct 失败后同一请求自动再跑 framework”。原因很直接：两次执行可能重复调用 SQL、处方审核或其他工具，也会让成本和延迟翻倍。回滚是部署配置，不是请求内重试。

## 已完成改动

1. `src/core/config.py`
   - `KNOWLEDGE_AGENT_MODE: react|framework`，默认 `react`。
   - `KNOWLEDGE_REACT_MAX_STEPS`，默认 4，范围 1-10。

2. `src/agents/workers/knowledge_agent.py`
   - 新增统一入口 `answer_knowledge_question()`。
   - react 返回 `ReActResult.answer`。
   - framework 创建带当前 user/role 的 Agent，并返回最后一条消息。
   - ReAct trace 首事件记录 `runner_start / mode=react`。

3. `src/agents/tools/worker_tools.py`
   - `UserContext` 增加默认 `role="patient"`。
   - `call_knowledge_agent` 接收注入式 `ToolRuntime[UserContext]`。
   - runtime 不出现在模型可见参数中，模型仍只看到 `message`。
   - user/session/role 从 API 一直传到 Knowledge 执行入口。

4. `src/agents/knowledge/tool_access.py`
   - SQL 角色：operator/admin/doctor。
   - 处方角色：doctor/pharmacist/admin。
   - framework tools 和自研 Registry 复用同一组常量，避免两种模式权限漂移。

5. `src/api/routers/chat.py`
   - 非流式 `ainvoke` 已传 patient context。
   - 审查时发现 SSE `astream` 漏传 context，已补齐。

6. `src/main.py`
   - 新增 `/` 服务发现 JSON，直接给出 `/docs`、`/health`、`/api/v1/chat`。
   - 之前访问 `/` 看到 `{"detail":"Not Found"}` 是路由不存在，不是服务没启动。
   - 项目仍然是后端 API，没有前端工程。

## TDD 过程

### Trace 模式事件

红灯：

```text
test_run_knowledge_react_records_mode_start
IndexError: list index out of range
```

根因：创建了 `AgentTracer`，但 Runner 启动前没有写模式事件。

修复：在构造 Runner 前记录：

```python
tracer.record(
    node="runner_start",
    status="ok",
    observation_summary="mode=react",
)
```

绿灯：该用例 `1 passed`。

### SSE 上下文

红灯：

```text
test_chat_stream_passes_patient_context_to_supervisor
AttributeError: 'NoneType' object has no attribute 'user_id'
```

根因：`chat()` 的 `ainvoke` 传了 context，`chat_stream()` 的 `astream` 没传。Knowledge tool 依赖 `runtime.context`，流式请求会在工具调用处失败。

修复：给 `astream` 传入相同的 `UserContext(user_id, session_id)`。

绿灯：该用例 `1 passed`。

### 根路径 404

红灯：`GET /` 返回 404。

修复：增加服务发现 JSON，不增加伪前端。

绿灯：根路由测试 `1 passed`，实际请求返回 HTTP 200。

## Memory 日期衰减复核

P1 的日期衰减没有丢：

```text
episodic bonus = 0.10 * 2 ** (-age_days / 180)
semantic bonus = 0.10，不随日期衰减
```

- 新 episodic 记忆：最高 `+0.10`。
- 180 天：`+0.05`。
- 360 天：`+0.025`。
- 同疾病多条命中只取最大 bonus，不累加。
- 半衰期可用 `MEMORY_DECAY_HALF_LIFE_DAYS` 配置。
- `0.60` 召回阈值和 180 天半衰期仍是工程默认值，必须在 P3 Benchmark 中校准。

Memory 专项复跑：`21 passed`。

## 验证结果

```text
P2 专项：17 passed
Memory 专项：21 passed
全量：80 passed, 3 skipped, 1 warning
compileall：通过
Python：3.11.9
```

实际 Uvicorn 烟测：

```text
GET /             -> 200
GET /health       -> 200
GET /docs         -> 200
GET /openapi.json -> 200
```

本机 `curl.exe` 默认经过代理时曾返回 502。加 `--noproxy "*"` 后返回正常 200；该 502 不是 FastAPI 响应。

## 启动和停止

前台启动：

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.main:app --host 127.0.0.1 --port 8080
```

停止前台服务：按 `Ctrl+C`。

结束占用 8080 的本项目 Uvicorn：

```powershell
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -match 'uvicorn.*src\.main:app.*--port 8080' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

2026-07-11 复核时 `8080` 未监听，当前服务未运行。需要时使用上面的前台命令重新启动。

## 残余风险

1. Docker Desktop 当前未启动，Redis、PostgreSQL、MinIO、Neo4j 相关业务不能做真实集成烟测。
2. Docker 未启动时，lifespan 的 MinIO 连接失败探测约拖慢启动 30 秒，之后应用会降级启动。
3. 3 个依赖真实 LLM/Redis/Neo4j 的测试仍 skipped。
4. `langchain-community` 有停止维护警告，需要在工程化阶段迁移独立集成包。
5. 当前没有 golden dataset，不能声称 ReAct 或 Memory 提升了准确率。

## 下一步

执行 P3 Benchmark：先做 30-50 条版本化样本，建立检索、生成和 Agent 三层 baseline，再校准 Memory 半衰期、召回阈值和 ReAct 工具选择。

## 2026-07-11 文档复核

- 重新执行 `compileall`：通过。
- 重新执行全量测试：`80 passed, 3 skipped, 1 warning in 10.27s`。
- `git diff --check`：通过。
- 独立 reviewer 因外部模型连接断开未返回结论，未把该次失败包装成审查通过。
- 新增总记录：`docs/resume-interview/10-completed-work-record-2026-07-11.md`。
