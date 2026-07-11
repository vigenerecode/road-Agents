# Knowledge ReAct 主路径接入设计

- 日期：2026-07-10
- 状态：已批准执行（用户要求按既定完善计划继续）
- 前置：P1 Memory 已完成，commit `8ece187`

## 1. 问题

`run_knowledge_react()` 已有 Registry、Trace 和循环控制，但 Supervisor 实际注册的 `call_knowledge_agent` 始终调用框架 `create_agent`，因此自研 Runner 只在单测和旁路入口中存在。

同时，framework 路径目前暴露全部 5 个工具，没有与 Registry 一致的角色过滤；它不能作为安全回滚路径。

## 2. 方案选择

采用 Worker 内切换：

```text
/api/v1/chat
  -> Supervisor
  -> call_knowledge_agent(runtime context)
  -> answer_knowledge_question(mode)
       -> react: run_knowledge_react
       -> framework: create_knowledge_agent
```

- 不在 API 层判断医学知识意图，保留 Supervisor 的职责。
- 不替换整个 Supervisor，控制改动范围。
- 默认 `react`，`framework` 作为显式回滚模式。
- 两种模式都接收同一 `user_id/session_id/role`。

## 3. 配置

- `KNOWLEDGE_AGENT_MODE=react|framework`，默认 `react`。
- `KNOWLEDGE_REACT_MAX_STEPS=4`，范围 1-10。
- 配置在进程启动时校验，非法值直接拒绝启动，不静默回退。

## 4. 权限

公共 `/api/v1/chat` 创建的 `UserContext.role` 默认为 `patient`，客户端不能直接提交 role。

工具角色策略集中在一个模块，framework 与 Registry 共用：

- NL2SQL：`operator/admin/doctor`。
- 处方审核：`doctor/pharmacist/admin`。
- 文档、图谱、多通道：所有角色。

## 5. 错误与回滚

- ReAct Runner 已把顶层异常转为安全 `ReActResult`，Worker 返回其 answer。
- 不在同一请求内自动二次执行 framework，避免工具副作用和成本翻倍。
- 运维通过 Feature Flag 回滚，重启后生效。
- 每次 ReAct 执行写 `runner_start` trace，记录 `mode=react`。

## 6. 测试

1. `answer_knowledge_question` 在 react/framework 两种模式路由正确。
2. user/session/role/max_steps 完整传递。
3. `call_knowledge_agent` 的 runtime 不出现在模型可见 schema。
4. patient 在两种模式都看不到 NL2SQL 和处方审核。
5. doctor 能看到两类受限工具。
6. 非流式 chat 函数经 Supervisor 工具入口走到 react，并保持响应协议。
7. 全量测试无回归。

## 7. 非目标

- 本阶段不做真实 token 级 SSE。
- 不实现 Evidence Critic。
- 不自动 fallback 到第二个 Agent loop。
- 不开放客户端自报角色。
