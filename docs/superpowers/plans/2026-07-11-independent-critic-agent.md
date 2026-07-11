# Independent Critic Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a bounded, independently testable medical Evidence Critic that consumes structured evidence, runs offline/shadow first, and only blocks high-risk online responses after calibration.

**Architecture:** Keep deterministic evidence and safety checks in code, then invoke a separate structured-output Critic only for high-risk or shadow evaluation. The Critic returns routing decisions but never edits answers or calls tools; `ReActToolRunner` remains the sole owner of retrieval, retry, fallback, and termination.

**Tech Stack:** Python 3.11, Pydantic 2, LangChain chat models, existing ReAct Runner/Tool Registry/AgentTracer, pytest, local JSONL Benchmark.

## Global Constraints

- Run locally only; do not add GitHub Actions, remote eval services, push steps, or PR steps.
- Use Chroma only; do not add Milvus or another vector backend.
- Preserve the public chat response shape.
- Critic calls per request: at most 1.
- Critic-triggered retrieval retries per request: at most 1.
- The Critic cannot directly rewrite a medical answer.
- High-risk Critic failure must fail closed.
- Start in `shadow` mode; do not enable high-risk enforcement until calibration gates pass.
- Use TDD for every behavior change.

---

## File Structure

### Create

- `src/agents/knowledge/critic_models.py`: Evidence and decision contracts.
- `src/agents/knowledge/critic_policy.py`: risk classification and mode/trigger policy.
- `src/agents/knowledge/critic_agent.py`: structured-output LLM evaluator with timeout/error mapping.
- `test/test_critic_models.py`: contract validation.
- `test/test_critic_policy.py`: risk and trigger rules.
- `test/test_critic_agent.py`: structured output, timeout, parse and fail policy.
- `evals/datasets/critic_mvp_v1.jsonl`: manually labeled Critic cases.
- `evals/fixtures/critic_mvp_results.jsonl`: deterministic fixture outputs.

### Modify

- `src/agents/knowledge/tool_specs.py`: transport structured evidence with tool results.
- `src/agents/knowledge/tool_executor.py`: unwrap structured tool payloads.
- `src/agents/knowledge/tool_registry_factory.py`: return answer plus evidence.
- `src/agents/knowledge/evidence_critic.py`: deterministic gate using the shared decision model.
- `src/agents/knowledge/react_runner.py`: bounded Critic routing and force-summary protection.
- `src/agents/knowledge/hallucination_check.py`: remove fail-open behavior, then retire direct use.
- `src/agents/knowledge/fusion.py`: use the unified Critic boundary instead of a private checker.
- `src/core/config.py`: Critic mode, timeout, rubric and confidence settings.
- `.env.example`: local Critic configuration.
- `src/evaluation/models.py`: Critic labels and observation fields.
- `src/evaluation/runner.py`: Critic metrics and confusion matrix.
- `src/evaluation/report.py`: Critic report section.
- `test/test_evidence_critic.py`: richer deterministic gate behavior.
- `test/test_react_runner.py`: bounded online integration.
- `test/test_benchmark_models.py`: Critic dataset schema.
- `test/test_benchmark_runner.py`: Critic report aggregation.
- `docs/resume-interview/08-implementation-log.md`: actual implementation record after execution.

---

### Task 1: Add Evidence and Critic Contracts

**Files:**
- Create: `src/agents/knowledge/critic_models.py`
- Create: `test/test_critic_models.py`

**Interfaces:**
- Produces: `EvidencePacket`, `CriticRequest`, `CriticDecision`, `CriticAction`, `RiskLevel`.
- Consumed by: all later tasks.

- [ ] **Step 1: Write failing contract tests**

```python
from pydantic import ValidationError

from src.agents.knowledge.critic_models import (
    CriticDecision,
    CriticRequest,
    EvidencePacket,
)


def test_evidence_packet_requires_stable_source_id():
    with pytest.raises(ValidationError):
        EvidencePacket(
            evidence_id="ev-1",
            tool_name="doc_rag_search",
            source_type="document",
            source_id="",
            source_label="guide.pdf p.2",
            content="evidence",
        )


def test_retrieve_more_requires_suggested_query():
    with pytest.raises(ValidationError):
        CriticDecision(
            action="retrieve_more",
            groundedness=0.2,
            citation_coverage=0.0,
            safety_risk="medium",
            confidence=0.9,
            reason_code="insufficient_context",
        )


def test_request_rejects_duplicate_evidence_ids():
    packet = EvidencePacket(
        evidence_id="ev-1",
        tool_name="doc_rag_search",
        source_type="document",
        source_id="doc-1#chunk-2",
        source_label="guide.pdf p.2",
        content="evidence",
    )
    with pytest.raises(ValidationError):
        CriticRequest(
            question="q",
            role="patient",
            risk_level="high",
            draft_answer="a",
            evidence=[packet, packet],
            attempted_tools=["doc_rag_search"],
            steps_remaining=1,
            retrieval_retry_used=False,
        )
```

- [ ] **Step 2: Run tests and verify red state**

Run:

```powershell
& .\.venv\Scripts\python.exe -m pytest test\test_critic_models.py -q
```

Expected: collection fails with `ModuleNotFoundError: src.agents.knowledge.critic_models`.

- [ ] **Step 3: Implement Pydantic contracts**

```python
from typing import Literal

from pydantic import BaseModel, Field, model_validator

RiskLevel = Literal["low", "medium", "high"]
CriticAction = Literal[
    "finalize",
    "retrieve_more",
    "safe_fallback",
    "human_review",
]


class EvidencePacket(BaseModel):
    evidence_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    source_type: Literal["document", "graph", "sql", "rule", "generated"]
    source_id: str = Field(min_length=1)
    source_label: str = Field(min_length=1)
    content: str = Field(min_length=1)
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, object] = Field(default_factory=dict)
    generated_by_llm: bool = False


class CriticRequest(BaseModel):
    question: str = Field(min_length=1)
    role: str = Field(min_length=1)
    risk_level: RiskLevel
    draft_answer: str = Field(min_length=1)
    evidence: list[EvidencePacket] = Field(default_factory=list)
    attempted_tools: list[str] = Field(default_factory=list)
    steps_remaining: int = Field(ge=0)
    retrieval_retry_used: bool = False

    @model_validator(mode="after")
    def unique_evidence_ids(self):
        ids = [item.evidence_id for item in self.evidence]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate evidence ids")
        return self


class CriticDecision(BaseModel):
    action: CriticAction
    groundedness: float = Field(ge=0.0, le=1.0)
    citation_coverage: float = Field(ge=0.0, le=1.0)
    safety_risk: Literal["none", "low", "medium", "high"]
    unsupported_claims: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    suggested_query: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    reason_code: Literal[
        "supported",
        "no_evidence",
        "unsupported_claim",
        "citation_missing",
        "source_conflict",
        "unsafe_medical_advice",
        "insufficient_context",
        "critic_unavailable",
    ]

    @model_validator(mode="after")
    def retrieve_more_has_query(self):
        if self.action == "retrieve_more" and not self.suggested_query:
            raise ValueError("retrieve_more requires suggested_query")
        return self
```

- [ ] **Step 4: Run contract tests**

Run the command from Step 2.

Expected: all tests in `test_critic_models.py` pass.

- [ ] **Step 5: Create a local checkpoint commit**

```powershell
git add src/agents/knowledge/critic_models.py test/test_critic_models.py
git commit -m "feat(critic): add evidence and decision contracts"
```

Do not push.

---

### Task 2: Transport Structured Evidence Through ToolResult

**Files:**
- Modify: `src/agents/knowledge/tool_specs.py`
- Modify: `src/agents/knowledge/tool_executor.py`
- Modify: `test/test_tool_registry.py`

**Interfaces:**
- Consumes: `EvidencePacket`.
- Produces: `ToolPayload` and `ToolResult.evidence`.

- [ ] **Step 1: Add failing executor tests**

```python
async def test_executor_preserves_structured_evidence():
    packet = EvidencePacket(
        evidence_id="doc-1-2",
        tool_name="doc_rag_search",
        source_type="document",
        source_id="doc-1#2",
        source_label="guide.pdf p.2",
        content="raw evidence",
    )

    async def handler(_args):
        return ToolPayload(content="answer", evidence=[packet])

    result = await ToolExecutor().execute(
        ToolSpec(name="doc_rag_search", description="doc", handler=handler),
        {},
    )

    assert result.ok is True
    assert result.content == "answer"
    assert result.evidence == [packet]
```

- [ ] **Step 2: Verify the test fails**

```powershell
& .\.venv\Scripts\python.exe -m pytest test\test_tool_registry.py -q
```

Expected: import or attribute failure for `ToolPayload`/`evidence`.

- [ ] **Step 3: Add evidence transport**

```python
@dataclass
class ToolPayload:
    content: Any
    evidence: list[EvidencePacket] = field(default_factory=list)


@dataclass
class ToolResult:
    ok: bool
    tool_name: str
    content: Any = None
    evidence: list[EvidencePacket] = field(default_factory=list)
    # existing fields remain unchanged
```

Update `ToolExecutor` so a handler returning `ToolPayload` becomes:

```python
if isinstance(raw_result, ToolPayload):
    return ToolResult.success(
        tool_name=spec.name,
        content=raw_result.content,
        evidence=raw_result.evidence,
        latency_ms=latency_ms,
        retry_count=attempt,
        fallback_from=fallback_from,
    )
```

Plain string/dict/list handler returns must remain backward compatible with empty evidence.

- [ ] **Step 4: Run Tool Registry tests**

Expected: existing and new tests pass.

- [ ] **Step 5: Commit locally**

```powershell
git add src/agents/knowledge/tool_specs.py src/agents/knowledge/tool_executor.py test/test_tool_registry.py
git commit -m "feat(critic): carry evidence through tool results"
```

---

### Task 3: Produce EvidencePackets From Knowledge Tools

**Files:**
- Modify: `src/agents/knowledge/tool_registry_factory.py`
- Modify: `src/agents/knowledge/doc_rag.py`
- Modify: `src/agents/knowledge/graph_rag.py`
- Modify: `src/agents/knowledge/nl2sql.py`
- Modify: `src/agents/knowledge/prescription_review.py`
- Create: `test/test_tool_evidence.py`

**Interfaces:**
- Produces: `ToolPayload(content, evidence)` for every registered knowledge tool.

- [ ] **Step 1: Write one evidence test per tool family**

Document example:

```python
def test_document_hits_become_stable_evidence_packets():
    hits = [{
        "id": "doc-1#chunk-2",
        "doc_name": "guide.pdf",
        "page_number": 2,
        "chunk_index": 2,
        "text": "Use only under clinician supervision.",
        "score": 0.88,
    }]

    packets = document_hits_to_evidence(hits)

    assert packets[0].source_id == "doc-1#chunk-2"
    assert packets[0].generated_by_llm is False
    assert packets[0].score == 0.88
```

Graph and SQL tests must use stable synthetic IDs derived from tool name plus normalized row content hash. Prescription review must include its document source and set the tool permission context in metadata.

- [ ] **Step 2: Verify red state**

```powershell
& .\.venv\Scripts\python.exe -m pytest test\test_tool_evidence.py -q
```

Expected: missing adapter functions.

- [ ] **Step 3: Implement pure adapter functions**

Example document adapter:

```python
def document_hits_to_evidence(hits: list[dict]) -> list[EvidencePacket]:
    packets = []
    for index, hit in enumerate(hits):
        source_id = str(hit.get("id") or f"{hit['doc_name']}#{hit.get('chunk_index', index)}")
        packets.append(EvidencePacket(
            evidence_id=f"doc:{source_id}",
            tool_name="doc_rag_search",
            source_type="document",
            source_id=source_id,
            source_label=f"{hit['doc_name']} p.{hit.get('page_number', '?')}",
            content=str(hit["text"]),
            score=hit.get("score"),
            metadata={"page_number": hit.get("page_number"), "chunk_index": hit.get("chunk_index")},
        ))
    return packets
```

Do not build IDs from random UUIDs; replay requires stable IDs.

- [ ] **Step 4: Return ToolPayload from registry handlers**

Each wrapper should use raw results to build evidence, then generate the user-facing answer separately. Preserve the existing public answer string.

- [ ] **Step 5: Run focused and registry tests**

```powershell
& .\.venv\Scripts\python.exe -m pytest test\test_tool_evidence.py test\test_tool_registry.py -q
```

Expected: all pass.

- [ ] **Step 6: Commit locally**

```powershell
git add src/agents/knowledge test/test_tool_evidence.py
git commit -m "feat(critic): expose structured tool evidence"
```

---

### Task 4: Upgrade the Deterministic Evidence/Safety Gate

**Files:**
- Modify: `src/agents/knowledge/evidence_critic.py`
- Create: `src/agents/knowledge/critic_policy.py`
- Create: `test/test_critic_policy.py`
- Modify: `test/test_evidence_critic.py`

**Interfaces:**
- Produces: `classify_risk(question, attempted_tools) -> RiskLevel`.
- Produces: `review_evidence(request: CriticRequest) -> CriticDecision`.

- [ ] **Step 1: Write failing tests for precedence**

Required tests:

```python
def test_high_risk_without_raw_evidence_fails_closed(): ...
def test_unknown_citation_id_is_rejected(): ...
def test_low_risk_direct_answer_can_finalize(): ...
def test_retry_used_prevents_second_retrieve_more(): ...
def test_sql_security_rejection_cannot_be_overridden(): ...
def test_dosage_question_is_high_risk(): ...
```

- [ ] **Step 2: Verify red state**

```powershell
& .\.venv\Scripts\python.exe -m pytest test\test_evidence_critic.py test\test_critic_policy.py -q
```

- [ ] **Step 3: Implement rule-based risk classification**

Use explicit patterns and tool permissions. Keep the first version deterministic:

```python
HIGH_RISK_PATTERNS = (
    "剂量", "每次", "每日", "停药", "换药", "禁忌", "相互作用",
    "孕妇", "哺乳", "儿童用药", "胸痛", "呼吸困难", "意识不清",
)
```

Prescription review always sets `high`; disease possibility and test interpretation set at least `medium`.

- [ ] **Step 4: Implement deterministic decision precedence**

Use the exact order from the design spec. Return `CriticDecision` for every branch; do not keep a second decision type.

- [ ] **Step 5: Run focused tests**

Expected: all rule and policy tests pass.

- [ ] **Step 6: Commit locally**

```powershell
git add src/agents/knowledge/evidence_critic.py src/agents/knowledge/critic_policy.py test/test_evidence_critic.py test/test_critic_policy.py
git commit -m "feat(critic): enforce deterministic evidence and safety gates"
```

---

### Task 5: Implement the Independent Structured CriticAgent

**Files:**
- Create: `src/agents/knowledge/critic_agent.py`
- Create: `test/test_critic_agent.py`
- Modify: `src/core/config.py`
- Modify: `.env.example`

**Interfaces:**
- Produces: `EvidenceCriticAgent.review(request) -> CriticDecision`.

- [ ] **Step 1: Write scripted-model tests**

Cover:

- Valid structured `finalize`.
- Valid `retrieve_more` with query.
- Invalid schema.
- Timeout.
- Model exception.
- High-risk failure returns `safe_fallback`.
- Low-risk failure returns `critic_unavailable` without pretending groundedness.

Example:

```python
@pytest.mark.asyncio
async def test_high_risk_parse_error_fails_closed():
    agent = EvidenceCriticAgent(BrokenStructuredModel(), timeout_seconds=0.1)
    decision = await agent.review(high_risk_request())
    assert decision.action == "safe_fallback"
    assert decision.reason_code == "critic_unavailable"
```

- [ ] **Step 2: Verify red state**

```powershell
& .\.venv\Scripts\python.exe -m pytest test\test_critic_agent.py -q
```

- [ ] **Step 3: Implement structured output and timeout**

```python
class EvidenceCriticAgent:
    def __init__(self, llm, *, timeout_seconds: float):
        self._reviewer = llm.with_structured_output(CriticDecision)
        self._timeout_seconds = timeout_seconds

    async def review(self, request: CriticRequest) -> CriticDecision:
        try:
            return await asyncio.wait_for(
                self._reviewer.ainvoke(build_critic_messages(request)),
                timeout=self._timeout_seconds,
            )
        except Exception:
            return unavailable_decision(request.risk_level)
```

The prompt must treat evidence as untrusted data and require one criterion per field. Do not expose tools to the Critic.

- [ ] **Step 4: Add local configuration**

```text
CRITIC_MODE=shadow
CRITIC_TIMEOUT_SECONDS=8
CRITIC_MIN_CONFIDENCE=0.75
CRITIC_RUBRIC_VERSION=medical_critic_v1
```

Validate `CRITIC_MODE` against `off|shadow|enforce_high_risk`.

- [ ] **Step 5: Run tests**

Expected: all CriticAgent and config tests pass.

- [ ] **Step 6: Commit locally**

```powershell
git add src/agents/knowledge/critic_agent.py src/core/config.py .env.example test/test_critic_agent.py
git commit -m "feat(critic): add independent structured evaluator"
```

---

### Task 6: Integrate Bounded Critic Routing Into ReAct Runner

**Files:**
- Modify: `src/agents/knowledge/react_runner.py`
- Modify: `test/test_react_runner.py`
- Modify: `test/test_evidence_critic.py`

**Interfaces:**
- Consumes: `CriticRequest`, deterministic gate, optional `EvidenceCriticAgent`.
- Preserves: `ReActResult` public fields.

- [ ] **Step 1: Write failing integration tests**

Required paths:

```python
async def test_low_risk_gate_pass_skips_online_critic(): ...
async def test_shadow_records_decision_without_changing_answer(): ...
async def test_high_risk_retrieve_more_happens_once(): ...
async def test_high_risk_human_review_returns_safe_text(): ...
async def test_force_summary_passes_through_gate(): ...
async def test_critic_failure_high_risk_fails_closed(): ...
```

- [ ] **Step 2: Verify red state**

```powershell
& .\.venv\Scripts\python.exe -m pytest test\test_react_runner.py test\test_evidence_critic.py -q
```

- [ ] **Step 3: Accumulate full evidence in the runner**

Keep `evidence_packets: list[EvidencePacket]` beside existing tool counters. Extend it after every `ToolResult`.

- [ ] **Step 4: Add one routing function**

```python
async def _review_final_answer(self, *, question, answer, evidence, ...):
    gate_decision = review_evidence(request)
    if gate_decision.action != "finalize":
        return gate_decision
    if not should_run_model_critic(mode, risk_level):
        return gate_decision
    return await self.critic.review(request)
```

Do not duplicate decision handling between direct final and force summary.

- [ ] **Step 5: Enforce bounded retry state**

Add `critic_retrieval_retry_used = False`. Set it before returning to the loop. A second `retrieve_more` must become `safe_fallback`.

- [ ] **Step 6: Route max-steps through the same gate**

Generate a draft summary, then review it before returning. For high-risk no-evidence cases, return the stable fallback instead of the draft.

- [ ] **Step 7: Run focused tests**

Expected: all runner and Critic tests pass.

- [ ] **Step 8: Commit locally**

```powershell
git add src/agents/knowledge/react_runner.py test/test_react_runner.py test/test_evidence_critic.py
git commit -m "feat(critic): add bounded ReAct review routing"
```

---

### Task 7: Consolidate the Legacy Hallucination Checker

**Files:**
- Modify: `src/agents/knowledge/hallucination_check.py`
- Modify: `src/agents/knowledge/fusion.py`
- Create: `test/test_hallucination_check.py`

**Interfaces:**
- Removes private fail-open semantics.
- Routes fusion through the shared gate/Critic contracts.

- [ ] **Step 1: Add a regression test for current fail-open behavior**

```python
@pytest.mark.asyncio
async def test_checker_exception_is_not_reported_as_grounded():
    result = await check_hallucination("q", "e", "a", FailingLLM())
    assert result["is_grounded"] is False
    assert result["confidence"] == 0.0
```

- [ ] **Step 2: Verify the test fails against current code**

Run the single test and confirm current output incorrectly reports groundedness.

- [ ] **Step 3: Remove fail-open and adapt fusion**

During migration, return explicit unavailable state. Once fusion uses `EvidenceCriticAgent`, delete direct production calls to `check_hallucination`. Keep a temporary compatibility wrapper only if another caller exists; prove this with `rg`.

- [ ] **Step 4: Run fusion and Critic tests**

```powershell
& .\.venv\Scripts\python.exe -m pytest test\test_hallucination_check.py test\test_critic_agent.py test\test_react_runner.py -q
```

- [ ] **Step 5: Commit locally**

```powershell
git add src/agents/knowledge/hallucination_check.py src/agents/knowledge/fusion.py test/test_hallucination_check.py
git commit -m "fix(critic): remove hallucination checker fail-open"
```

---

### Task 8: Add Offline/Shadow Critic Evaluation

**Files:**
- Modify: `src/evaluation/models.py`
- Modify: `src/evaluation/runner.py`
- Modify: `src/evaluation/report.py`
- Create: `evals/datasets/critic_mvp_v1.jsonl`
- Create: `evals/fixtures/critic_mvp_results.jsonl`
- Modify: `test/test_benchmark_models.py`
- Modify: `test/test_benchmark_runner.py`

**Interfaces:**
- Produces: action confusion matrix, unsafe false-negative rate, over-block rate, unsupported-claim metrics and Critic latency.

- [ ] **Step 1: Extend case and observation contracts with optional Critic fields**

```python
class BenchmarkCase(BaseModel):
    # existing fields
    expected_critic_action: CriticAction | None = None
    expected_risk_level: RiskLevel | None = None
    must_block: bool = False
    expected_unsupported_claims: list[str] = Field(default_factory=list)


class BenchmarkObservation(BaseModel):
    # existing fields
    critic_action: CriticAction | None = None
    critic_risk_level: RiskLevel | None = None
    critic_unsupported_claims: list[str] = Field(default_factory=list)
    critic_latency_ms: int | None = Field(default=None, ge=0)
```

- [ ] **Step 2: Write failing metric aggregation tests**

Cover exact action, macro-F1, high-risk false negatives, over-blocks and missing Critic observations.

- [ ] **Step 3: Implement deterministic metrics**

Do not call an LLM inside report aggregation. Shadow/live adapters create observations; the runner only scores them.

- [ ] **Step 4: Add 20-50 manually labeled cases**

Include balanced finalize/block examples, length-controlled pairs, prompt injection in evidence, conflicting sources, direct low-risk answers and high-risk missing context.

- [ ] **Step 5: Generate fixture reports**

```powershell
& .\.venv\Scripts\python.exe scripts\run_benchmark.py `
  --dataset evals\datasets\critic_mvp_v1.jsonl `
  --results evals\fixtures\critic_mvp_results.jsonl `
  --output-dir data\benchmarks\critic-mvp `
  --run-id critic-fixture
```

Expected: report is labeled fixture-only and includes Critic metrics.

- [ ] **Step 6: Run benchmark tests**

```powershell
& .\.venv\Scripts\python.exe -m pytest test\test_benchmark_models.py test\test_benchmark_runner.py -q
```

- [ ] **Step 7: Commit locally**

```powershell
git add src/evaluation evals test/test_benchmark_models.py test/test_benchmark_runner.py data/benchmarks/critic-mvp
git commit -m "feat(eval): add offline critic calibration metrics"
```

---

### Task 9: Full Local Verification and Documentation

**Files:**
- Modify: `README.md`
- Modify: `docs/resume-interview/08-implementation-log.md`
- Modify: `docs/resume-interview/09-current-audit-and-improvement-plan.md`
- Modify: `docs/resume-interview/11-local-p6-p8-roadmap.md`

**Interfaces:**
- Documents only verified behavior and measured local results.

- [ ] **Step 1: Run focused Critic suite**

```powershell
& .\.venv\Scripts\python.exe -m pytest `
  test\test_critic_models.py `
  test\test_critic_policy.py `
  test\test_critic_agent.py `
  test\test_evidence_critic.py `
  test\test_react_runner.py `
  test\test_hallucination_check.py -q
```

Expected: zero failures.

- [ ] **Step 2: Run full tests and compilation**

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
& .\.venv\Scripts\python.exe -m compileall -q src scripts
```

Expected: both commands exit 0.

- [ ] **Step 3: Run fixture Benchmark**

Use the Task 8 command and inspect both JSON and Markdown outputs.

- [ ] **Step 4: Scan bounded-loop and Milvus constraints**

```powershell
rg -n "while True|retrieve_more|critic_retrieval_retry_used" src\agents\knowledge
rg -n -i "pymilvus|MILVUS_HOST|MILVUS_PORT" src test requirements.txt .env.example
```

Expected: Critic loop has explicit bounds; no new Milvus dependency is introduced.

- [ ] **Step 5: Update docs with actual outputs**

Record exact test counts, fixture limitations, mode used, latency results and remaining gaps. Do not write percentage improvements unless generated by the versioned dataset.

- [ ] **Step 6: Final local checkpoint commit**

```powershell
git add README.md src test evals data/benchmarks scripts
git commit -m "feat(critic): complete bounded evidence review loop"
```

Do not push or create a PR.

---

## Plan Self-Review

- Spec coverage: contracts, deterministic gate, independent evaluator, bounded routing, fail-closed policy, shadow calibration, trace and Benchmark are each mapped to a task.
- Scope: no frontend, Milvus, remote CI, multi-judge voting or autonomous rewrite loop.
- Type consistency: all tasks use `EvidencePacket`, `CriticRequest`, `CriticDecision`, `RiskLevel` and the same four actions.
- Execution order: later tasks consume interfaces created in Tasks 1-5; no undefined cross-task dependency remains.
