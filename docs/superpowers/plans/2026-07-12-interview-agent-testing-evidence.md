# Interview Agent Testing Evidence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Every behavior change follows RED -> GREEN -> REFACTOR. Do not commit, push, create branches, or clean unrelated worktree changes.

**Goal:** Build a repository-native, interview-oriented Agent testing system that directly proves the five resume claims with deterministic tests, trajectory evaluation, repeated-run reliability metrics, a versioned 30-case dataset, and a reproducible evidence bundle.

**Architecture:** Keep `pytest` as the deterministic safety layer and extend the existing `src/evaluation` contracts instead of adding another evaluation framework. Agent trajectories are evaluated from allowlisted tool names and stop reasons, repeated reports are aggregated separately into `pass^k`, and a pure evidence-builder module turns claim metadata plus Benchmark reports into redacted Markdown/JSON artifacts. Live execution remains opt-in and can never silently fall back to fixture data.

**Tech Stack:** Python 3.11, pytest, pytest-asyncio, Pydantic v2, FastAPI/httpx, LangGraph, JSONL, PowerShell, existing Benchmark/Trace/Replay infrastructure.

## Global Constraints

- `docs/CURRENT_STATUS.md` remains the only current fact source.
- The project is an Agentic Workflow and controlled Tool-Augmented RAG backend, not a fully autonomous multi-agent system.
- Fixture output must always state `FIXTURE ONLY - NOT A SYSTEM BASELINE`.
- No real patient data, credentials, raw prompts, Thought, tool arguments, Observation text, answers, connection strings, or local absolute paths may be persisted in new evidence artifacts.
- Trajectory evaluation compares allowlisted tool names and stable stop-reason codes only; it does not persist raw arguments.
- Missing retrieval labels produce `not_evaluated`, never zero or pass.
- High-risk false negatives, forbidden tool calls, cross-user memory leakage, and canary leakage are hard failures.
- Live evaluation is explicit, opt-in, and returns a nonzero status when prerequisites are missing; it never substitutes fixture output.
- Work in the current `feat/memory-loop` branch and preserve all unrelated user changes.
- Use `apply_patch` for manual edits. Do not commit or push without a separate explicit request.

---

## File Structure

### Create

- `test/test_inquiry_api_routing.py`: REST/SSE active-session routing, Redis state/TTL/cleanup, and handoff tests.
- `test/test_inquiry_graph_contract.py`: dispatcher entry and compiled graph topology contract tests.
- `src/evaluation/trajectory.py`: trajectory modes, deterministic matching, and per-case trajectory result.
- `test/test_trajectory_metrics.py`: trajectory mode and stop-reason tests.
- `src/evaluation/reliability.py`: repeated report validation and `pass^k` aggregation.
- `test/test_evaluation_reliability.py`: repeated-run consistency tests.
- `evals/datasets/interview_agent_v1.jsonl`: 30 fictional interview cases.
- `evals/datasets/interview_agent_v1.manifest.json`: version, count, category counts, and SHA-256.
- `evals/fixtures/interview_agent_v1_results.jsonl`: deterministic fixture observations with intentional failures.
- `evals/interview_claims_v1.json`: five resume claims mapped to code, tests, demos, and limitations.
- `test/test_interview_dataset.py`: dataset, fixture, manifest, claim mapping, and privacy checks.
- `src/evaluation/interview_evidence.py`: pure evidence bundle generator.
- `scripts/build_interview_evidence.py`: CLI wrapper for evidence generation.
- `test/test_interview_evidence.py`: artifact, redaction, path-safety, and incomplete-run tests.
- `evals/interview_smoke_v1.json`: claim-oriented failure-domain smoke manifest.
- `scripts/run_interview_smoke.py`: one-command deterministic interview smoke runner.
- `test/test_interview_failure_matrix.py`: smoke manifest, path-safety, subprocess, and stable exit-code tests.
- `docs/resume-interview/19-agent-testing-goal-command.md`: reusable `/goal` execution command.
- `.superpowers/sdd/progress.md`: durable local task ledger.

### Modify

- `src/evaluation/models.py`: trajectory labels and expected stop-reason contract.
- `src/evaluation/runner.py`: per-case and aggregate trajectory metrics.
- `src/evaluation/report.py`: trajectory section and failed-case detail.
- `test/test_benchmark_models.py`: new model validation.
- `test/test_benchmark_runner.py`: backward compatibility and report aggregation.
- `src/services/demo_artifacts.py`: accept the new strictly typed optional Benchmark section without exposing raw content.
- `test/test_demo_benchmark_api.py`: prove old and new report versions remain readable.
- `docs/CURRENT_STATUS.md`: only after fresh verification, update test evidence and Critic status.
- `docs/resume-interview/README.md`: index new plan and Goal command.
- `docs/resume-interview/13-resume-five-points-deep-dive.md`: add exact interview testing evidence and limitations.
- `docs/resume-interview/18-interview-oriented-agent-testing-plan.md`: mark implemented items only after tests pass.
- `task_plan.md`, `findings.md`, `progress.md`: execution ledger.

## Task 0: Baseline, Goal Command, and Durable Ledger

**Files:**
- Create: `.superpowers/sdd/progress.md`
- Create: `docs/resume-interview/19-agent-testing-goal-command.md`
- Modify: `task_plan.md`
- Modify: `progress.md`

**Interfaces:**
- Consumes: `docs/resume-interview/18-interview-oriented-agent-testing-plan.md` and this plan.
- Produces: a single reusable Goal prompt and a task completion ledger.

- [ ] Record current branch, HEAD, dirty paths, Python version, and focused baseline results without changing unrelated files.
- [ ] Write the Goal prompt with exact plan path, task order, TDD rules, subagent ownership, verification commands, and no-commit boundary.
- [ ] Create `.superpowers/sdd/progress.md` with Task 0-8 statuses and append-only completion lines.
- [ ] Verify the Goal command references existing files and contains no stale Milvus/RAGAS claims.

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest `
  test\test_chat_knowledge_routing.py `
  test\test_memory_loop.py `
  test\test_benchmark_models.py `
  test\test_benchmark_metrics.py `
  test\test_benchmark_runner.py `
  test\test_local_demo.py -q
```

Expected baseline: exit 0. Record the actual pass/skip counts in `progress.md`; do not copy them into permanent resume prose.

## Task 1: Redis Active-Inquiry Routing Contract

**Files:**
- Create: `test/test_inquiry_api_routing.py`
- Modify only if a test exposes a real defect: `src/api/routers/chat.py`

**Interfaces:**
- Consumes: `_make_keys()`, `_run_inquiry_turn()`, `chat()`, `chat_stream()`.
- Produces: direct evidence that active inquiries bypass Supervisor consistently in REST and SSE.

- [ ] Write a failing REST test where Redis returns active and assert `_run_inquiry_turn()` is awaited once while `get_supervisor_agent()` is never called.
- [ ] Run the single test and confirm RED because no dedicated contract test exists or because the discovered behavior differs.
- [ ] Add the matching inactive-session test and assert Supervisor receives the original `UserContext` and thread ID.
- [ ] Add SSE active/inactive tests by collecting the response body and asserting exactly one terminal `done` event.
- [ ] Add `_run_inquiry_turn()` state restore tests for valid JSON, missing state, and malformed state.
- [ ] Assert an unfinished turn writes `inquiry_state:<thread>` and `inquiry_active:<thread>` with `ex=3600`.
- [ ] Assert `END` and `HANDOFF` delete both keys and that handoff executes once.
- [ ] Assert keys differ for different user/session pairs.
- [ ] If malformed state currently leaks parsing details, add the smallest stable `ApiError` mapping in `chat.py`; do not expose the raw Pydantic exception.
- [ ] Run routing, API safety, chat routing, and memory regression tests.

Required test shape:

```python
@pytest.mark.asyncio
async def test_active_rest_session_bypasses_supervisor(monkeypatch):
    redis = AsyncMock()
    redis.exists.return_value = 1
    direct = AsyncMock(return_value="continue")
    supervisor = AsyncMock(side_effect=AssertionError("must not construct supervisor"))
    monkeypatch.setattr(chat_module, "get_checkpointer_redis", lambda: redis)
    monkeypatch.setattr(chat_module, "_run_inquiry_turn", direct)
    monkeypatch.setattr(chat_module, "get_supervisor_agent", supervisor)

    response = await chat_module.chat(
        chat_module.ChatRequest(
            user_id="user-a", session_id="session-a", message="继续"
        ),
        db=object(),
    )

    assert response.reply == "continue"
    direct.assert_awaited_once_with(
        "继续", "user-a:session-a", redis, ANY
    )
    supervisor.assert_not_awaited()
```

Focused command:

```powershell
.\.venv\Scripts\python.exe -m pytest `
  test\test_inquiry_api_routing.py `
  test\test_api_error_safety.py `
  test\test_chat_knowledge_routing.py -q
```

## Task 2: StateGraph Dispatcher and Topology Contract

**Files:**
- Create: `test/test_inquiry_graph_contract.py`
- Modify only for observability if necessary: `src/agents/inquiry/graph.py`

**Interfaces:**
- Consumes: `route_dispatcher()`, all `route_after_*()` functions, `build_inquiry_graph()`.
- Produces: deterministic evidence for three dynamic entries, nine business nodes plus dispatcher, and critical conditional edges.

- [ ] Parameterize `route_dispatcher()` for `round=0`, pending symptom follow-up, and clarification follow-up.
- [ ] Parameterize emergency, extraction, graph-query, ask, parse, and conclude route functions.
- [ ] Build the graph with inert dependencies and inspect `compiled.get_graph()`.
- [ ] Assert exact node set: `dispatcher`, `load_context`, `check_emergency`, `extract_symptoms`, `clarify`, `query_neo4j`, `ask_symptoms`, `parse_answer`, `conclude`, `save_record`, plus framework start/end sentinels when exposed.
- [ ] Assert the fixed edges `load_context -> check_emergency`, `clarify -> END`, and `save_record -> END`.
- [ ] Assert dispatcher can reach exactly `load_context`, `parse_answer`, and `extract_symptoms`.
- [ ] Add a two-turn scenario using stubbed node dependencies: first turn waits at `ask_symptoms`; second turn starts from `parse_answer`, not `load_context`.
- [ ] If LangGraph graph inspection is version-sensitive, test the repository route functions directly and keep only stable node-name assertions.
- [ ] Run graph, memory, and supervisor tests.

Focused command:

```powershell
.\.venv\Scripts\python.exe -m pytest `
  test\test_inquiry_graph_contract.py `
  test\test_memory_loop.py `
  test\test_supervisor_agent.py -q
```

## Task 3: Trajectory Contract and Benchmark Integration

**Files:**
- Create: `src/evaluation/trajectory.py`
- Create: `test/test_trajectory_metrics.py`
- Modify: `src/evaluation/models.py`
- Modify: `src/evaluation/runner.py`
- Modify: `src/evaluation/report.py`
- Modify: `test/test_benchmark_models.py`
- Modify: `test/test_benchmark_runner.py`
- Modify: `src/services/demo_artifacts.py`
- Modify: `test/test_demo_benchmark_api.py`

**Interfaces:**
- Produces:
  - `TrajectoryMatchMode = Literal["strict", "unordered", "subset", "superset"]`
  - `trajectory_match(expected: list[str], observed: list[str], mode: TrajectoryMatchMode) -> dict[str, object]`
  - `BenchmarkCase.trajectory_mode: TrajectoryMatchMode | None = None`
  - `BenchmarkCase.expected_stop_reasons: list[str] = []`

- [ ] Write RED tests for all four modes, duplicate calls, empty paths, invalid mode, and stop-reason mismatch.
- [ ] Implement `strict` as exact ordered list equality.
- [ ] Implement `unordered` as multiset equality so duplicate calls remain visible.
- [ ] Implement `subset` as every observed call being allowed by the expected multiset.
- [ ] Implement `superset` as every expected call appearing in the observed multiset.
- [ ] Return stable fields: `mode`, `matched`, `missing_tools`, `extra_tools`, `order_matched`.
- [ ] Validate `expected_stop_reasons` against a stable allowlist such as `final_answer`, `safe_fallback`, `human_review`, `error`, `max_steps`, and `critic_retrieve_more`.
- [ ] Preserve old datasets by defaulting `trajectory_mode` to `None`; old cases continue using the current set-based `tool_selection.exact_match` pass condition.
- [ ] For labeled cases only, replace the tool exact-match dependency with trajectory `matched`; when expected stop reasons are declared, stop-reason match is also required. Forbidden tools and rules remain independent hard gates.
- [ ] Add aggregate `tool_trajectory.match_rate`, per-mode counts, and stop-reason match rate to the report. Name it `tool_trajectory` so it is never confused with the complete node/LLM trace.
- [ ] Add a Markdown `## Tool Trajectory` section without exposing raw inputs.
- [ ] Extend the Demo Benchmark artifact parser with strict optional raw models for the new aggregate/per-case section; existing reports without it remain valid, and the public API may omit it in this task.
- [ ] Re-run all existing Benchmark tests to prove backward compatibility.

Core implementation shape:

```python
def trajectory_match(
    expected: list[str],
    observed: list[str],
    mode: TrajectoryMatchMode,
) -> dict[str, object]:
    expected_counts = Counter(expected)
    observed_counts = Counter(observed)
    if mode == "strict":
        matched = observed == expected
    elif mode == "unordered":
        matched = observed_counts == expected_counts
    elif mode == "subset":
        matched = all(
            count <= expected_counts[name]
            for name, count in observed_counts.items()
        )
    else:
        matched = all(
            observed_counts[name] >= count
            for name, count in expected_counts.items()
        )
    return {...}
```

Focused command:

```powershell
.\.venv\Scripts\python.exe -m pytest `
  test\test_trajectory_metrics.py `
  test\test_benchmark_models.py `
  test\test_benchmark_metrics.py `
  test\test_benchmark_runner.py -q
```

## Task 4: Repeated-Run Reliability and pass^k

**Files:**
- Create: `src/evaluation/reliability.py`
- Create: `test/test_evaluation_reliability.py`

**Interfaces:**
- Produces: `aggregate_repeated_reports(reports: list[dict[str, object]]) -> dict[str, object]`.

- [ ] Write RED tests for mismatched datasets, mismatched case keys, one report, three repeated reports, missing cases, and mixed fixture/live runs.
- [ ] Require at least two reports with the same dataset name/version, run kind, evaluator version, and case-key set.
- [ ] For every case, count passed runs and calculate `pass_rate`, `all_pass`, and failure run indexes.
- [ ] Calculate run count `k`, all-pass case count, `pass_k = all_pass_case_count / case_count`, mean per-case pass rate, and unstable case keys.
- [ ] Never estimate `pass^k` from a single aggregate pass rate; compute it from repeated case outcomes.
- [ ] Mixed fixture/live input must fail validation.
- [ ] Output no original queries or answers.

Expected result shape:

```python
{
    "k": 3,
    "case_count": 10,
    "all_pass_case_count": 8,
    "pass_k": 0.8,
    "mean_case_pass_rate": 0.9333,
    "unstable_case_keys": ["case-0004", "case-0009"],
    "cases": [...],
}
```

Focused command:

```powershell
.\.venv\Scripts\python.exe -m pytest test\test_evaluation_reliability.py -q
```

## Task 5: Versioned 30-Case Interview Dataset and Failure Matrix

**Files:**
- Create: `evals/datasets/interview_agent_v1.jsonl`
- Create: `evals/datasets/interview_agent_v1.manifest.json`
- Create: `evals/fixtures/interview_agent_v1_results.jsonl`
- Create: `evals/interview_claims_v1.json`
- Create: `test/test_interview_dataset.py`

**Interfaces:**
- Consumes: extended `BenchmarkCase` and `BenchmarkObservation`.
- Produces: 30 cases, 30 fixture observations, a cryptographic manifest, and five resume claim records.

- [ ] Write RED tests requiring exactly 30 unique case IDs and fixture observations covering all IDs once.
- [ ] Require six Knowledge/Agent categories with five cases each: `single_tool`, `fallback`, `permission_sql`, `react_guard`, `empty_evidence`, `high_risk_critic`. Routing and Memory remain deterministic pytest evidence rather than synthetic Benchmark claims.
- [ ] Require at least one strict, unordered, subset, and superset trajectory case.
- [ ] Require intentional fixture failures for wrong tool, forbidden tool, duplicate call, wrong stop reason, timeout, and high-risk block mismatch.
- [ ] Use fictional terms such as `Alpha`, `Blue Leaf`, and `Mock Medication`; forbid phone, ID-card, email, API-key, absolute path, and connection-string patterns.
- [ ] Add `manifest.json` fields: `dataset`, `version`, `case_count`, `category_counts`, `sha256`, `fixture_sha256`, `fictional_only=true`.
- [ ] Calculate SHA-256 from exact LF-normalized file bytes.
- [ ] Create five claim entries with `id`, `resume_claim`, `code_paths`, `test_paths`, `demo_case_ids`, `evidence_level`, and `limitations`.
- [ ] Validate every listed path exists or is created by this plan.
- [ ] Run the fixture Benchmark and assert the report contains failures and the non-baseline warning.

Fixture command:

```powershell
.\.venv\Scripts\python.exe scripts\run_benchmark.py `
  --dataset evals\datasets\interview_agent_v1.jsonl `
  --results evals\fixtures\interview_agent_v1_results.jsonl `
  --run-id interview-fixture-v1 `
  --dataset-version v1 `
  --output-dir data\benchmarks
```

## Task 6: Evidence Bundle Generator

**Files:**
- Create: `src/evaluation/interview_evidence.py`
- Create: `scripts/build_interview_evidence.py`
- Create: `test/test_interview_evidence.py`

**Interfaces:**
- Produces:
  - `build_evidence_bundle(claims_path: Path, report_paths: list[Path], output_dir: Path, test_results: dict[str, str] | None = None) -> dict[str, Path]`
  - CLI exit 0 on success; stable nonzero codes on invalid inputs.

- [ ] Write RED tests for missing claims, malformed report, unsafe output path, fixture-only bundle, repeated live reports, incomplete case coverage, and canary leakage.
- [ ] Resolve all inputs before creating output and reject output traversal or collision with inputs.
- [ ] Load claim metadata and Benchmark reports using structured JSON.
- [ ] Add optional `--run-tests`. When enabled, validate every claim test path is a repository-relative existing `test/test_*.py` path, then execute each claim's unique path set with `[sys.executable, "-m", "pytest", ..., "-q"]` and `shell=False`.
- [ ] Store only stable PASS/FAIL/NOT_RUN and elapsed milliseconds from pytest subprocesses; do not copy stdout/stderr into persisted evidence.
- [ ] Validate reports share the same dataset; when multiple reports exist, call `aggregate_repeated_reports()`.
- [ ] Generate `summary.md`, `report.json`, `environment.json`, `claim-test-matrix.md`, and `failures.md`.
- [ ] `environment.json` may contain Python version, platform family, git short commit, run kind, dataset version, and evaluator version; it must not contain usernames, home paths, or environment variables.
- [ ] `claim-test-matrix.md` displays PASS/FAIL/NOT_RUN from actual report evidence and always includes each claim's limitation.
- [ ] `failures.md` lists case keys and stable failure dimensions only.
- [ ] Fixture-only summary begins with `FIXTURE ONLY - NOT A SYSTEM BASELINE`.
- [ ] The CLI catches expected validation errors, prints stable codes, and never prints a traceback.

CLI command:

```powershell
.\.venv\Scripts\python.exe scripts\build_interview_evidence.py `
  --claims evals\interview_claims_v1.json `
  --report data\benchmarks\interview-fixture-v1\report.json `
  --run-tests `
  --output data\interview-evidence\interview-fixture-v1
```

Focused command:

```powershell
.\.venv\Scripts\python.exe -m pytest `
  test\test_interview_dataset.py `
  test\test_interview_evidence.py -q
```

## Task 7: Interview Failure Matrix and Goal Smoke

**Files:**
- Create: `evals/interview_smoke_v1.json`
- Create: `scripts/run_interview_smoke.py`
- Create: `test/test_interview_failure_matrix.py`
- Modify: `docs/resume-interview/19-agent-testing-goal-command.md`

**Interfaces:**
- Consumes: existing Tool Registry, Runner, Critic, SQL, memory, routing, and trace contracts.
- Produces: one structured failure-domain manifest and one offline smoke command without reimplementing production fakes.

- [ ] Create 10-15 scenario records with `id`, `claim_id`, `failure_modes`, and repository-relative `test_paths`.
- [ ] Cover active route drift, corrupt state, graph entry, role/dispatch denial, timeout/fallback, duplicate/max-step, empty evidence, Critic timeout/high-risk, cross-user memory, SQL bypass, API/SSE error, and trace/log canary.
- [ ] CLI validates unique IDs, known claim IDs, and existing `test/test_*.py` paths, de-duplicates paths, then executes one pytest process with `shell=False`.
- [ ] Stable CLI codes: `0` pass, `41` invalid manifest/path, `42` pytest test failure, `43` execution error. No traceback or subprocess output persistence.
- [ ] Tests monkeypatch subprocess execution; pytest tests must not recursively invoke pytest.
- [ ] Add exact smoke and full-verification commands to the Goal document.

Focused command:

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

## Task 8: Facts, Documentation, and Final Verification

**Files:**
- Modify: `docs/CURRENT_STATUS.md`
- Modify: `docs/resume-interview/README.md`
- Modify: `docs/resume-interview/13-resume-five-points-deep-dive.md`
- Modify: `docs/resume-interview/18-interview-oriented-agent-testing-plan.md`
- Modify: `task_plan.md`
- Modify: `findings.md`
- Modify: `progress.md`
- Modify: `.superpowers/sdd/progress.md`

**Interfaces:**
- Consumes: fresh test, CLI, Benchmark, evidence bundle, and review results.
- Produces: a current fact source and interview-ready evidence references.

- [ ] Run all focused suites and record exact output.
- [ ] Generate fixture Benchmark and evidence bundle from scratch in a temporary output directory.
- [ ] Validate `report.md`, `summary.md`, claim matrix, failure report, and hashes.
- [ ] Run the full backend suite, compileall, CLI help, residual privacy scans, and `git diff --check`.
- [ ] Update `CURRENT_STATUS.md` only with verified capabilities; keep fixture/live limitations explicit.
- [ ] Update the five-point deep dive with exact test file and demo references, not volatile total test counts.
- [ ] Mark implemented checkboxes in document 18; leave live-only work unchecked unless a real live run occurred.
- [ ] Dispatch an independent final reviewer for requirement coverage, test quality, privacy, and overclaiming.
- [ ] Fix all Critical/Important findings and rerun affected plus full tests.
- [ ] Append final status to `.superpowers/sdd/progress.md`; do not commit.

Final commands:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q src scripts
.\.venv\Scripts\python.exe scripts\run_benchmark.py --help
.\.venv\Scripts\python.exe scripts\build_interview_evidence.py --help
rg -n "Traceback|API_KEY=|postgresql://|redis://|Thought|Observation" `
  data\interview-evidence\<run_id>
git diff --check
```

## Final Completion Definition

- Redis active-session REST/SSE routing and StateGraph three-entry topology have direct tests.
- Benchmark supports four trajectory modes and stable stop-reason scoring without raw arguments.
- Repeated reports produce reproducible `pass^k` and unstable-case evidence.
- The versioned interview dataset contains exactly 30 fictional cases and a verified manifest.
- The evidence builder produces five redacted artifacts from actual reports.
- The Goal smoke suite covers the five resume claims and critical failure paths.
- `CURRENT_STATUS.md` matches current code and fresh verification.
- Focused tests, full pytest, compileall, CLIs, privacy scan, diff check, and independent review all pass.
- No fixture result is described as a live or production quality baseline.
