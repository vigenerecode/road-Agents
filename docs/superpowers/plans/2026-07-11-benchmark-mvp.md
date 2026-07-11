# Benchmark MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立不依赖真实 LLM 或外部服务的 Knowledge Agent 离线评测 MVP，校验版本化样例和观察结果，计算确定性指标，并输出 JSON/Markdown 报告。

**Architecture:** Pydantic 模型定义数据契约，纯函数计算指标，runner 校验 JSONL 并聚合，report 负责落盘，CLI 只解析参数。fixture 只证明框架可运行，不作为系统 baseline。

**Tech Stack:** Python 3.11, Pydantic 2, Python standard library, pytest.

## Global Constraints

- 不新增 RAGAS、datasets、evaluate 或模型依赖。
- 不调用 LLM，不启动 Docker，不依赖外部服务。
- 第一版固定 12 条样例。
- fixture 报告必须显示 `FIXTURE ONLY - NOT A SYSTEM BASELINE`。
- 无文档相关性标签时检索指标必须为 `not_evaluated`。
- 每项行为先写失败测试，再写最小实现。

---

### Task 0: P2 Checkpoint

**Files:**
- Stage: `.env.example`
- Stage: `src/agents/knowledge/tool_access.py`
- Stage: `src/agents/knowledge/tool_registry_factory.py`
- Stage: `src/agents/knowledge/tools.py`
- Stage: `src/agents/tools/worker_tools.py`
- Stage: `src/agents/workers/knowledge_agent.py`
- Stage: `src/api/routers/chat.py`
- Stage: `src/core/config.py`
- Stage: `src/main.py`
- Stage: `test/test_app_routes.py`
- Stage: `test/test_chat_knowledge_routing.py`
- Stage: `test/test_knowledge_routing.py`

**Produces:** 独立 P2 commit，P3 tracked diff 从干净状态开始。

- [x] 运行 `compileall`、全量 `pytest`、`git diff --check`，结果 `80 passed, 3 skipped`。
- [x] 用显式路径暂存上述文件；cached diff 不含根目录规划文件和 `docs/`。
- [x] 提交：`742ca56 feat(knowledge): route supervisor worker through ReAct mode`。

---

### Task 1: Evaluation Data Contracts

**Files:**
- Create: `src/evaluation/__init__.py`
- Create: `src/evaluation/models.py`
- Create: `test/test_benchmark_models.py`

**Produces:** `BenchmarkCase`, `BenchmarkObservation`, `RunMetadata`, `ALLOWED_TOOLS`。

- [x] 写失败测试：未知工具、expected/forbidden 相交、非法 role/run_kind、负计数、steps 小于工具调用数。
- [x] 运行测试，确认 `src.evaluation` 不存在而失败。
- [x] 实现 `BenchmarkCase`，字段严格匹配设计文档，工具白名单固定为 5 个 Registry 工具名。
- [x] 实现 `BenchmarkObservation`，计数非负且 `steps >= len(tool_calls)`。
- [x] 实现 `RunMetadata`，默认 `evaluator_version="1.0"`、`top_k=5`。
- [x] 专项测试：`10 passed`。
- [x] 提交：`dcfe330 feat(eval): add benchmark data contracts`。

关键测试形状：

```python
with pytest.raises(ValidationError, match="overlap"):
    BenchmarkCase(
        id="case-1",
        query="问题",
        role="patient",
        expected_tools=["doc_rag_search"],
        forbidden_tools=["doc_rag_search"],
    )
```

---

### Task 2: Deterministic Metrics

**Files:**
- Create: `src/evaluation/metrics.py`
- Create: `test/test_benchmark_metrics.py`

**Produces:**

| Function | Inputs | Return |
| --- | --- | --- |
| `tool_selection_metrics` | expected/observed/forbidden `list[str]` | `dict[str, object]` |
| `retrieval_metrics` | relevant/retrieved `list[str]`, keyword-only `top_k: int` | `dict[str, object]` |
| `nearest_rank_percentile` | `values: list[int]`, `quantile: float` | `int | None` |
| `rule_compliance` | `BenchmarkCase`, answer string | `dict[str, object]` |

- [x] 写失败测试：工具 precision/recall/F1、权限违规、空集合边界和重复调用。
- [x] 写失败测试：Recall@K、MRR、Context Precision；无标签返回 `not_evaluated`。
- [x] 写失败测试：nearest-rank P50/P95。
- [x] 写失败测试：required/forbidden term、medical disclaimer、unauthorized refusal。
- [x] 红灯：`ModuleNotFoundError: src.evaluation.metrics`。
- [x] 实现纯函数；比例 round 4 位，percentile 使用 `ceil(q*n)`。
- [x] 专项 `15 passed`；models+metrics `25 passed`。
- [x] 提交：`ad53e7e feat(eval): add deterministic benchmark metrics`。

---

### Task 3: Runner and Reports

**Files:**
- Create: `src/evaluation/runner.py`
- Create: `src/evaluation/report.py`
- Create: `test/test_benchmark_runner.py`

**Produces:**

| Function | Inputs | Return |
| --- | --- | --- |
| `load_cases` | dataset `Path` | `list[BenchmarkCase]` |
| `load_observations` | result `Path` | `list[BenchmarkObservation]` |
| `evaluate_run` | cases, observations, `RunMetadata` | report `dict[str, object]` |
| `write_reports` | report dict, output directory | JSON path and Markdown path tuple |

- [x] 写失败测试：重复 case、未知 observation、重复 observation、混合 run_kind、JSON 行错误定位。
- [x] 写失败测试：部分运行列出 missing IDs 且 `complete_run=false`。
- [x] 写失败测试：聚合工具、检索、Agent、规则指标。
- [x] 写失败测试：fixture Markdown 顶部必须有非 baseline 警告。
- [x] 实现 JSONL loader、聚合器和报告落盘。
- [x] 报告固定包含 metadata、summary、tool_selection、retrieval、agent、rule_compliance、cases、limitations。
- [x] 自审补空数据集红绿测试；专项 `12 passed`，三组共 `37 passed`。
- [x] 提交：`baac7e4 feat(eval): add offline benchmark runner`。

---

### Task 4: Dataset, Demo Fixture and CLI

**Files:**
- Create: `evals/datasets/knowledge_mvp_v1.jsonl`
- Create: `evals/fixtures/knowledge_mvp_demo_results.jsonl`
- Create: `scripts/run_benchmark.py`
- Modify: `.gitignore`
- Modify: `test/test_benchmark_runner.py`

- [x] 写失败测试：数据集恰好 12 个唯一 case，fixture 完整覆盖且 run_kind 全为 fixture。
- [x] 写失败测试：`main(argv)` 成功返回 0 并写出两个报告。
- [x] 添加 12 个 case：doc 3、graph 2、multi 2、SQL allow/deny、prescription allow/deny、fallback 1。
- [x] fixture 包含 mismatch、权限违规、timeout、fallback，避免合成满分。
- [x] 实现 CLI 参数：dataset、results、output-dir、run-id、dataset-version、model、embedding-model、top-k。
- [x] 校验错误打印 `benchmark failed: <reason>` 并返回 1。
- [x] 仓库已忽略整个 `data/`，无需增加重复 ignore 规则。
- [x] CLI 生成 `data/benchmarks/mvp-fixture/report.json` 和 `report.md`。
- [x] fixture 警告、`not_evaluated`、失败指标均出现在报告。
- [x] 提交：`515a63d feat(eval): add benchmark MVP dataset and CLI`。

---

### Task 5: Verification and Documentation

**Files:**
- Modify: `task_plan.md`
- Modify: `findings.md`
- Modify: `progress.md`
- Modify ignored docs: `docs/resume-interview/08-implementation-log.md`
- Modify ignored docs: `docs/resume-interview/09-current-audit-and-improvement-plan.md`
- Create ignored docs: `docs/superpowers/plans/2026-07-11-benchmark-mvp-PROGRESS.md`

- [x] Benchmark 专项：`40 passed`。
- [x] `compileall -q src test scripts` 通过。
- [x] 全量：`120 passed, 3 skipped, 1 warning`。
- [x] `git diff --check` 通过。
- [x] 生成目录被忽略，fixture 报告明确不是 baseline。
- [x] 文档记录实际测试数、commit、命令、限制，并把 P4 Evidence Critic 标成下一步。
- [x] P3 tracked 文件已分步提交，根目录规划文件未提交。
