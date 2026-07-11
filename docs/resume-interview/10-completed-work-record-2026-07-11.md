# 已完成任务记录

> **历史完成记录：** 本文的测试数字和“下一阶段”仅代表记录时点。唯一当前状态与 evidence manifest 见 [`../CURRENT_STATUS.md`](../CURRENT_STATUS.md)。

> 更新日期：2026-07-11
> 分支：`feat/memory-loop`
> Python：3.11.9
> 当前结论：P1 Memory、P2 Knowledge ReAct、P3 Benchmark MVP 和 P4 规则型 Evidence Critic MVP 已实现；独立 Critic 与 P6-P8 处于已确认设计阶段。

## 一、完成状态

| 任务 | 状态 | 直接证据 |
| --- | --- | --- |
| Python 3.11 环境 | 完成 | `.venv` 为 Python 3.11.9 |
| 默认向量后端改为 Chroma | 完成 | `VECTOR_BACKEND=chroma` |
| Memory 高置信写回 | 完成 | `node_save_record` 和 `test_memory_loop.py` |
| Memory 跨会话召回 | 完成 | `node_load_context` 和 Memory 专项测试 |
| Memory 日期衰减 | 完成 | `confidence.py`、`MEMORY_DECAY_HALF_LIFE_DAYS` |
| Knowledge ReAct 主路径 | 完成 | `answer_knowledge_question`、`call_knowledge_agent` |
| framework 显式回滚 | 完成 | `KNOWLEDGE_AGENT_MODE=framework` |
| framework/Registry 权限一致 | 完成 | `tool_access.py` 和角色测试 |
| 非流式/SSE 上下文传递 | 完成 | `chat.py` 和 API 集成测试 |
| Benchmark MVP | 完成 | `src/evaluation/`、12 条 fixture、JSON/Markdown 报告 |
| 规则型 Evidence Critic | 完成 | `evidence_critic.py`、`test_evidence_critic.py` |
| 独立 Critic Agent | 设计完成 | `docs/superpowers/specs/2026-07-11-independent-critic-agent-design.md` |
| 根路径 404 说明与修复 | 完成 | `GET /` 返回服务发现 JSON |
| 自动化回归 | 完成 | `80 passed, 3 skipped, 1 warning` |
| Benchmark baseline | 未开始 | 下一阶段 P3 |

## 二、P1 Memory 闭环

### 已实现

1. 只有高置信、非强制结束的问诊结论才写入 Chroma。
2. 低置信、`force_conclude=True`、匿名用户和 Store 异常均不会污染长期记忆。
3. 下一会话按原始字符串 user namespace 召回，不把账号 ID 强制转换为数据库整数。
4. 默认最多召回 5 条，最低相似度为 `0.60`。
5. 旧字符串记忆和旧 Redis 数字 patient ID 可以继续反序列化。
6. NaN 时间戳和非法 confidence 会被拒绝。

### 日期衰减

日期衰减只作用于 `episodic` 问诊事件：

```text
bonus = 0.10 * 2 ** (-age_days / 180)
```

实际含义：

- 新记忆：最高 `+0.10`。
- 180 天：`+0.05`。
- 360 天：`+0.025`。
- `semantic` 过敏史、长期病史等稳定事实不自动衰减。
- 同一疾病命中多条记忆时只取最强 bonus，不累加。

配置项：

```env
MEMORY_RECALL_LIMIT=5
MEMORY_RECALL_MIN_SCORE=0.60
MEMORY_DECAY_HALF_LIFE_DAYS=180
```

P1 提交：

```text
8ece187 feat(memory): complete recall loop with temporal decay
```

P1 专项验证：`21 passed`。

## 三、P2 Knowledge ReAct 主路径

### 路由结构

```text
POST /api/v1/chat
  -> Supervisor
  -> call_knowledge_agent
  -> answer_knowledge_question(mode)
       -> react（默认）
       -> framework（显式回滚）
```

没有绕过 Supervisor。Supervisor 仍负责意图识别，只有 Knowledge Worker 默认进入自研 ReAct Runner。

### 模式配置

```env
KNOWLEDGE_AGENT_MODE=react
KNOWLEDGE_REACT_MAX_STEPS=4
```

`KNOWLEDGE_AGENT_MODE` 只接受 `react` 或 `framework`。没有做同一请求内自动 fallback，因为双执行会重复工具副作用，并让成本和延迟翻倍。

### 上下文与权限

1. `call_knowledge_agent` 使用注入式 `ToolRuntime[UserContext]`。
2. 模型可见参数仍然只有 `message`，runtime 不暴露给模型。
3. public chat 默认角色固定为 `patient`。
4. SQL 角色：operator/admin/doctor。
5. 处方审核角色：doctor/pharmacist/admin。
6. framework tools 与自研 Registry 共用同一权限常量。
7. 非流式 `ainvoke` 与 SSE `astream` 都传递 user/session/patient context。

### Trace

ReAct 启动时首先记录：

```text
node=runner_start
status=ok
observation_summary=mode=react
```

这样 trace/replay 可以明确区分执行模式。

## 四、根网址和前端

之前访问 `http://127.0.0.1:8080/` 得到：

```json
{"detail":"Not Found"}
```

原因是当时没有定义 `/` 路由，不是 Uvicorn 没启动。现在根路径返回：

```json
{
  "name": "tiangong-agent",
  "status": "ok",
  "docs": "/docs",
  "health": "/health",
  "chat": "/api/v1/chat"
}
```

项目仍然没有前端工程。当前可用的是 FastAPI API 和 Swagger 文档，不应把项目描述成 AI 全栈。

## 五、TDD 修复过程

### runner_start trace

失败信号：事件列表为空，测试在读取第一条事件时出现 `IndexError`。

修复：Runner 构造前写入 `runner_start / mode=react`。同一测试由红转绿。

### SSE context

失败信号：流式调用捕获到的 context 为 `None`，访问 `user_id` 出现 `AttributeError`。

修复：给 `agent.astream()` 传入与非流式入口相同的 `UserContext`。同一测试由红转绿。

### 根路径

失败信号：`GET /` 返回 404。

修复：增加轻量服务发现 JSON，不伪造前端页面。根路由测试由红转绿。

## 六、2026-07-11 最新验证

执行命令：

```powershell
.\.venv\Scripts\python.exe -m compileall -q src test
.\.venv\Scripts\python.exe -m pytest -q
git diff --check
```

结果：

```text
compileall: passed
pytest: 80 passed, 3 skipped, 1 warning in 10.27s
git diff --check: passed
```

唯一 warning 是 `langchain-community` 停止维护提示。3 个 skipped 仍依赖真实 LLM、Redis 或 Neo4j。

## 七、运行状态与命令

2026-07-11 检查时，`8080` 没有监听，当前服务未运行。

启动：

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.main:app --host 127.0.0.1 --port 8080
```

验证：

```powershell
curl.exe --noproxy "*" http://127.0.0.1:8080/
curl.exe --noproxy "*" http://127.0.0.1:8080/health
```

停止前台服务：按 `Ctrl+C`。

结束后台 Uvicorn：

```powershell
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -match 'uvicorn.*src\.main:app.*--port 8080' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

## 八、当前限制

1. P2 已由 commit `742ca56` 提交；P3 Benchmark MVP 和 P4 规则 Critic MVP 也已完成。
2. `docs/` 被 `.gitignore` 第 74 行整体忽略；当前项目明确保持纯本地，因此本文和后续路线不会上传 GitHub。
3. Docker Desktop 当时未运行，真实 PostgreSQL、Redis、MinIO、Neo4j 集成未复测。
4. Benchmark 已有 fixture 框架，但无真实 Chroma 文档索引和 relevance 标签，不能声称 ReAct、Memory 或 Critic 提升了准确率。
5. 当前生产依赖和 compose 仍有 Milvus 遗留；已决定在 P6 中彻底删除，不再保留可选后端。
6. 规则 Critic 仍不做 claim-to-source；direct final 和 force_summary 仍有边界，独立 Critic 目前只有设计文档。

## 九、下一步

当前后续路线为：

1. P4 独立 Critic：先建立 EvidencePacket 和统一决策契约，再接离线/shadow，只对高风险医疗回答在线强制。
2. P5 Hybrid Retrieval：延期，直到存在真实文档索引和 relevance 标签。
3. P6：Python 3.11 + Chroma only，彻底删除 pymilvus、Milvus、etcd 和 Attu。
4. P7：minimal/standard 本地运行模式、依赖检查超时、错误收敛和 PowerShell 脚本。
5. P8：四类药物安全 fixture 案例，生成本地 summary、report 和 trace。

详细路线见 [`11-local-p6-p8-roadmap.md`](./11-local-p6-p8-roadmap.md)。独立 Critic 设计见 [`../superpowers/specs/2026-07-11-independent-critic-agent-design.md`](../superpowers/specs/2026-07-11-independent-critic-agent-design.md)。
