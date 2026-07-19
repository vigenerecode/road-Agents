# Agent 测试增强 Goal 执行命令

> 本文保存可复制的 Codex `/goal` 指令。当前会话已按同等目标创建并开始执行；该命令用于后续新会话恢复或重新验收。

```text
/goal 在当前仓库 D:\GitLibrary\Healthy-Agent\tiangong-agent、当前 feat/memory-loop 分支和现有工作区上，完整执行 docs/superpowers/plans/2026-07-12-interview-agent-testing-evidence.md。

目标：为简历五点建立可复现的 Agent 测试证据，补齐 Redis 活跃问诊路由、StateGraph 三入口与拓扑、轨迹四模式评测、重复运行 pass^k、30 条版本化 interview dataset、跨组件故障矩阵和一键面试证据包。

执行要求：
1. 首先读取 AGENTS.md、docs/CURRENT_STATUS.md、docs/resume-interview/18-interview-oriented-agent-testing-plan.md、正式 implementation plan、task_plan.md、findings.md、progress.md 和 .superpowers/sdd/progress.md（若存在）。
2. 使用 pua Skill 的证据优先、闭环和失败换路协议；使用 superpowers:test-driven-development，所有行为变更必须观察 RED 后再实现 GREEN。
3. 使用 subagent-driven-development：每个实现任务交给新 worker，明确独占文件范围；每个任务完成后交给独立 reviewer 做规格与质量双重审查。子代理不得回滚、清理或覆盖其他人的工作。
4. 保留当前所有无关修改；禁止 git reset --hard、checkout --、clean、自动提交、push、建 PR 或删除用户数据。
5. fixture/live 必须严格分离。没有真实 live run 时，禁止写模型准确率、RAGAS、医疗正确率或生产 baseline；所有 fixture 报告必须显示 FIXTURE ONLY。
6. 新 Trace、Benchmark 和 evidence artifacts 不得持久化患者原文、Thought、完整参数、Observation、答案、凭据、连接串、用户名或本机绝对路径。
7. 严格按 Task 0 -> 8 顺序推进；当前关键路径不因子代理等待而停工。失败两次必须换本质不同方案并记录证据。
8. 每个任务完成后更新 .superpowers/sdd/progress.md、task_plan.md 和 progress.md；当前事实只写入 docs/CURRENT_STATUS.md。
9. 最终必须运行：新增 focused suite、全部相关旧测试、全量 pytest、compileall、两个 CLI --help、fixture Benchmark、证据包生成、hash/manifest 检查、canary 泄漏扫描和 git diff --check。
10. 最后派发独立全局 reviewer；修复全部 Critical/Important 后重跑验证。只有每个完成条件都有当前命令输出证据时才标记 goal complete。

交付：
- 生产/测试/评测代码和 30 条数据集；
- data/interview-evidence/<run_id>/ 下的 summary.md、report.json、environment.json、claim-test-matrix.md、failures.md；
- 更新后的 CURRENT_STATUS、面试五点深挖和测试计划；
- 最终报告说明改动文件、测试命令、实际结果、fixture/live 边界与残余风险。
```

## 快速专项验收命令

```powershell
.\.venv\Scripts\python.exe -m pytest `
  test\test_inquiry_api_routing.py `
  test\test_inquiry_graph_contract.py `
  test\test_trajectory_metrics.py `
  test\test_evaluation_reliability.py `
  test\test_interview_dataset.py `
  test\test_interview_evidence.py `
  test\test_interview_failure_matrix.py -q
```

## 完整验收命令

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src scripts
.\.venv\Scripts\python.exe scripts\run_benchmark.py --help
.\.venv\Scripts\python.exe scripts\build_interview_evidence.py --help
git diff --check
```

