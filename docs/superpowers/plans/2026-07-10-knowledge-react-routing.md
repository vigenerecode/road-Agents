# Knowledge ReAct Main-Path Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 将自研 Knowledge ReAct Runner 接入 Supervisor 实际 Worker 工具入口，并保留权限一致的 framework 回滚模式。

**Architecture:** API 和 Supervisor 不改路由职责；`call_knowledge_agent` 从 `ToolRuntime` 读取上下文并调用 Knowledge Worker 的统一执行函数。统一角色策略同时约束 framework tools 和 Tool Registry。

**Tech Stack:** Python 3.11, FastAPI, LangChain 1.3, LangGraph, pytest.

**Status:** Completed on 2026-07-10. Verification: `80 passed, 3 skipped, 1 warning`; `compileall` passed; `/`, `/health`, and `/docs` returned HTTP 200.

## Global Constraints

- 默认模式为 `react`，只允许 `react|framework`。
- public chat role 固定默认为 `patient`。
- 不做请求内双执行 fallback。
- 测试不依赖真实 LLM、Redis、Neo4j 或 PostgreSQL。

---

### Task 1: 配置与统一执行入口

**Files:**
- Modify: `src/core/config.py`
- Modify: `.env.example`
- Modify: `src/agents/workers/knowledge_agent.py`
- Test: `test/test_knowledge_routing.py`

- [x] 写 react/framework 路由失败测试，使用 fake runner 和 fake framework agent 捕获参数。
- [x] 运行：`.venv/Scripts/python.exe -m pytest test/test_knowledge_routing.py -q`，确认统一入口不存在而失败。
- [x] 新增 `KNOWLEDGE_AGENT_MODE`、`KNOWLEDGE_REACT_MAX_STEPS`。
- [x] 新增：

```python
async def answer_knowledge_question(
    question: str,
    *,
    db_session=None,
    user_id: str = "anonymous",
    role: str = "patient",
    session_id: str | None = None,
    mode: str | None = None,
) -> str:
    ...
```

- [x] react 调 `run_knowledge_react` 并返回 `result.answer`；framework 创建带当前上下文的 Agent 并返回最后消息。
- [x] 运行专项测试确认通过。

### Task 2: Supervisor Worker runtime 接线

**Files:**
- Modify: `src/agents/tools/worker_tools.py`
- Test: `test/test_knowledge_routing.py`

- [x] 为 `UserContext` 增 `role: str = "patient"`。
- [x] 给 `call_knowledge_agent` 增 `runtime: ToolRuntime[UserContext]`。
- [x] 将 message、user_id、session_id、role 传给统一执行入口。
- [x] 断言 `call_knowledge_agent.args` 仅含 `message`，runtime 不暴露给模型。
- [x] 用手工构造的 ToolRuntime 调 `call_knowledge_agent.coroutine`，验证上下文传递。

### Task 3: framework 与 Registry 权限一致

**Files:**
- Create: `src/agents/knowledge/tool_access.py`
- Modify: `src/agents/knowledge/tools.py`
- Modify: `src/agents/knowledge/tool_registry_factory.py`
- Test: `test/test_knowledge_routing.py`
- Test: `test/test_tool_role_filter.py`

- [x] 定义 `OPERATION_ROLES`、`PRESCRIPTION_ROLES` 和 `tool_visible_to_role()`。
- [x] framework 工具构建后按当前 role 过滤。
- [x] Registry 的 `allowed_roles` 复用同一常量。
- [x] patient：仅 docs/graph/multi；operator：增加 SQL；doctor：增加 SQL 和处方。
- [x] 运行两套角色过滤测试。

### Task 4: API 到 ReAct 的无外部依赖集成测试

**Files:**
- Create: `test/test_chat_knowledge_routing.py`

- [x] FakeRedis 返回无活跃问诊。
- [x] FakeSupervisor 在 `ainvoke` 中调用实际 `call_knowledge_agent.coroutine`。
- [x] monkeypatch 统一执行入口，捕获 API 创建的 UserContext。
- [x] 直接调用 `chat(ChatRequest(...), db=None)`。
- [x] 断言响应协议、user/session、默认 patient role 正确。
- [x] 补 SSE `astream` 上下文测试，修复流式入口漏传 patient context。

### Task 5: Trace、回归与文档

**Files:**
- Modify: `src/agents/workers/knowledge_agent.py`
- Modify: `docs/resume-interview/08-implementation-log.md`
- Modify: `docs/resume-interview/09-current-audit-and-improvement-plan.md`

- [x] ReAct tracer 首事件记录 `runner_start` 和 `mode=react`。
- [x] 运行专项测试。
- [x] 运行 `.venv/Scripts/python.exe -m compileall -q src test`。
- [x] 运行 `.venv/Scripts/python.exe -m pytest -q`。
- [x] 更新测试总数、主路径状态、回滚命令和残余风险。
- [x] 增加根路径服务发现响应，避免把 FastAPI `/` 404 误判为启动失败。
