# P0.5 Safety Baseline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:test-driven-development` for every production-code change. The primary agent owns edits; read-only subagents review independent surfaces to avoid shared-worktree conflicts.

**Goal:** Make empty evidence, high-risk fallback, public errors, telemetry, and current-status documentation fail closed before P6/P4/P7/P8 work continues.

**Architecture:** Add a minimal tri-state evidence compatibility layer (`None` = legacy unknown, `0` = explicit empty, `>0` = usable evidence) without implementing the full P4 `EvidencePacket`. Route every unsafe terminal path to fixed safety messages, expose only stable error metadata, and replace trace/log payload capture with allowlisted operational fields.

**Tech Stack:** Python 3.11, FastAPI, pytest/pytest-asyncio, httpx ASGITransport, ChromaDB 1.5.x, Loguru.

## Global Constraints

- Preserve the existing dirty worktree: do not overwrite unrelated `README.md`, `app/`, `app.zip`, or root planning-file content.
- Use `apply_patch` for edits.
- Do not commit or push unless the user separately authorizes it.
- Write each regression test first and run it to observe the expected RED result before production edits.
- P0.5 must not introduce the full P4 `EvidencePacket` or an online LLM Critic.
- Empty stores and empty hits are successful executions with zero evidence, not failures and not usable evidence.
- Hallucination-check errors, all-empty/all-failed tools, max-step fallback, and the model-only Drug Agent must not emit deterministic medical conclusions.
- REST, SSE, and `/health/deps` may expose only stable error codes, fixed messages, and a trace ID; never traceback text, exception messages, connection strings, secrets, or local paths.
- Persisted trace/log data must not contain raw thought, patient content, full arguments, direct user/session/patient identifiers, tokens, or answer/evidence text.
- Keep `/health` as process liveness; knowledge evidence readiness belongs in `/health/deps`.

---

### Task P05-A: Explicit empty-evidence semantics and max-step gate

**Files:**
- Modify: `src/agents/knowledge/tool_specs.py`
- Modify: `src/agents/knowledge/tool_executor.py`
- Modify: `src/agents/knowledge/doc_rag.py`
- Modify: `src/agents/knowledge/tool_registry_factory.py`
- Modify: `src/agents/knowledge/evidence_critic.py`
- Modify: `src/agents/knowledge/react_runner.py`
- Test: `test/test_tool_registry.py`
- Test: `test/test_react_runner.py`
- Create: `test/test_doc_rag_evidence.py`

**Interfaces:**
- Produces `ToolPayload(content: Any, evidence_count: int)`.
- Extends `ToolResult.evidence_count: int | None` and `ToolResult.has_evidence: bool`.
- `None` retains legacy non-empty-content inference; `0` is explicit empty; positive values are explicit evidence.

- [ ] **Step 1: Write executor RED tests**

```python
async def test_executor_preserves_explicit_empty_evidence():
    async def handler(_args):
        return ToolPayload("未找到相关信息", evidence_count=0)
    result = await ToolExecutor().execute(_spec("docs", handler), {"question": "q"})
    assert result.ok is True
    assert result.content == "未找到相关信息"
    assert result.evidence_count == 0
    assert result.has_evidence is False

async def test_executor_keeps_legacy_text_evidence_compatible():
    async def handler(_args):
        return "legacy answer"
    result = await ToolExecutor().execute(_spec("legacy", handler), {"question": "q"})
    assert result.evidence_count is None
    assert result.has_evidence is True
```

- [ ] **Step 2: Run executor tests and confirm RED**

Run: `.venv\Scripts\python.exe -m pytest test/test_tool_registry.py -q`

Expected: import/attribute failures for `ToolPayload`, `evidence_count`, or `has_evidence`.

- [ ] **Step 3: Implement the minimal tri-state payload**

```python
@dataclass(frozen=True)
class ToolPayload:
    content: Any
    evidence_count: int

@property
def has_evidence(self) -> bool:
    if not self.ok:
        return False
    if self.evidence_count is not None:
        return self.evidence_count > 0
    return bool(str(self.content or "").strip())
```

`ToolExecutor.execute()` unwraps `ToolPayload`; ordinary handler results keep `evidence_count=None`.

- [ ] **Step 4: Run executor tests and confirm GREEN**

Run: `.venv\Scripts\python.exe -m pytest test/test_tool_registry.py -q`

- [ ] **Step 5: Write document and Runner RED tests**

```python
async def test_doc_tool_marks_no_hits_as_explicit_empty(...):
    payload = await search_docs_with_evidence(...)
    assert payload.evidence_count == 0
    assert "未找到" in payload.content

async def test_nonempty_empty_evidence_is_not_counted_as_success(...):
    # handler returns ToolPayload("未找到相关信息", 0)
    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE

async def test_max_steps_never_calls_model_force_summary(...):
    assert result.stop_reason == "max_steps"
    assert result.answer == MAX_STEPS_SAFETY_MESSAGE
    assert llm.calls == max_steps
    assert all(event.node != "force_summary" for event in tracer.events)
```

- [ ] **Step 6: Run document/Runner tests and confirm RED**

Run: `.venv\Scripts\python.exe -m pytest test/test_doc_rag_evidence.py test/test_react_runner.py test/test_evidence_critic.py -q`

Expected: empty status text is accepted as evidence and max steps invokes the LLM once more.

- [ ] **Step 7: Implement explicit document evidence and terminal gates**

- Add `search_docs_with_evidence()`; keep `search_docs()` returning the legacy string via `.content`.
- Make the Registry document handler return `ToolPayload`.
- Count `result.has_evidence`, not string truthiness.
- Track explicit empty results separately from failed tools.
- On max steps return a fixed non-diagnostic safety message without invoking `_force_summary()`.
- Preserve direct-final compatibility when no tool was attempted; risk-classified direct-final gating remains P4 scope.

- [ ] **Step 8: Run focused tests and confirm GREEN**

Run: `.venv\Scripts\python.exe -m pytest test/test_tool_registry.py test/test_doc_rag_evidence.py test/test_react_runner.py test/test_evidence_critic.py -q`

---

### Task P05-B: Chroma liveness, readiness, and record counts

**Files:**
- Modify: `src/infra/vector_store.py`
- Modify: `src/main.py`
- Test: `test/test_vector_store.py`
- Test: `test/test_app_routes.py`

**Interfaces:**
- Keeps `health() -> bool` as heartbeat/liveness.
- Adds `collection_count(name: str) -> int | None`.
- Adds `status(required_collections: tuple[str, ...]) -> dict[str, Any]` with `ok`, `ready`, `collection_count`, `record_count`, and per-required-collection counts.

- [ ] **Step 1: Write readiness RED tests**

```python
def test_chroma_readiness_distinguishes_missing_empty_and_populated(tmp_path):
    store = ChromaVectorStore(str(tmp_path / "chroma"))
    assert store.health() is True
    assert store.collection_count("knowledge_docs") is None
    assert store.status(("knowledge_docs",))["ready"] is False
    store._collection("knowledge_docs")
    assert store.collection_count("knowledge_docs") == 0
    assert store.status(("knowledge_docs",))["record_count"] == 0
```

```python
def test_search_missing_collection_does_not_create_it(tmp_path):
    store = ChromaVectorStore(str(tmp_path / "chroma"))
    assert store.search("missing", [1.0, 0.0]) == []
    assert store.collection_count("missing") is None
```

- [ ] **Step 2: Run vector tests and confirm RED**

Run: `.venv\Scripts\python.exe -m pytest test/test_vector_store.py -q`

- [ ] **Step 3: Implement non-mutating inspection**

Use `client.list_collections()` to test existence before `get_collection()`; do not call `get_or_create_collection()` from read-only search/status paths.

- [ ] **Step 4: Add `/health/deps` readiness RED test**

```python
assert body["dependencies"]["vector_store"]["ok"] is True
assert body["dependencies"]["vector_store"]["ready"] is False
assert body["dependencies"]["vector_store"]["record_count"] == 0
assert body["status"] == "degraded"
```

- [ ] **Step 5: Implement health output and confirm GREEN**

Run: `.venv\Scripts\python.exe -m pytest test/test_vector_store.py test/test_app_routes.py -q`

---

### Task P05-C: Hallucination and multi-channel fail-closed behavior

**Files:**
- Modify: `src/agents/knowledge/hallucination_check.py`
- Modify: `src/agents/knowledge/fusion.py`
- Modify: `src/agents/knowledge/doc_rag.py`
- Modify: `src/agents/knowledge/graph_rag.py`
- Modify: `src/agents/knowledge/tool_registry_factory.py`
- Create: `test/test_hallucination_check.py`

**Interfaces:**
- Checker failures return `is_grounded=False`, `confidence=0.0`, and a fixed internal `error_code`.
- Fusion returns a fixed safety answer when validation fails and exposes `evidence_count=0` to Registry callers.

- [ ] **Step 1: Write checker/fusion RED tests**

```python
async def test_checker_exception_is_not_reported_as_grounded():
    result = await check_hallucination("q", "e", "a", RaisingLLM())
    assert result["is_grounded"] is False
    assert result["confidence"] == 0.0

async def test_fusion_ungrounded_draft_is_blocked(...):
    result = await multi_channel_search(...)
    assert result == INSUFFICIENT_EVIDENCE_MESSAGE
    assert "未经证据支持的明确剂量" not in result
```

- [ ] **Step 2: Run and confirm RED**

Run: `.venv\Scripts\python.exe -m pytest test/test_hallucination_check.py -q`

- [ ] **Step 3: Implement strict raw-search mode and safe fusion result**

- Add `raise_on_error=True` only for Registry/Fusion strict paths; keep friendly legacy wrappers compatible.
- Distinguish all-channel failure from successful zero hits internally, while exposing only fixed safety text to users.
- Never append an ungrounded draft to the response.

- [ ] **Step 4: Run and confirm GREEN**

Run: `.venv\Scripts\python.exe -m pytest test/test_hallucination_check.py test/test_react_runner.py -q`

---

### Task P05-D: Disable the model-only Drug Agent path

**Files:**
- Modify: `src/agents/tools/worker_tools.py`
- Modify: `src/agents/supervisor_agent.py`
- Create: `test/test_drug_agent_safety.py`

**Interfaces:**
- `call_drug_agent` remains registered for routing compatibility but returns one fixed safety response and never invokes `get_drug_agent()`.

- [ ] **Step 1: Write the RED test**

```python
async def test_drug_worker_does_not_invoke_model_without_evidence(monkeypatch):
    monkeypatch.setattr(worker_tools, "get_drug_agent", forbidden)
    answer = await call_drug_agent.coroutine(message="P05_CANARY 具体吃多少药")
    assert answer == DRUG_AGENT_DISABLED_MESSAGE
    assert "P05_CANARY" not in answer
```

- [ ] **Step 2: Run and confirm RED**

Run: `.venv\Scripts\python.exe -m pytest test/test_drug_agent_safety.py -q`

- [ ] **Step 3: Replace model invocation with the fixed safety response**

Update Supervisor prompt text so it does not promise evidence-backed Drug Agent functionality before P4/P8 wiring exists.

- [ ] **Step 4: Run and confirm GREEN**

Run: `.venv\Scripts\python.exe -m pytest test/test_drug_agent_safety.py test/test_chat_knowledge_routing.py -q`

---

### Task P05-E: Stable REST, SSE, and dependency error envelopes

**Files:**
- Create: `src/core/error_response.py`
- Modify: `src/core/exceptions.py`
- Modify: `src/middlewares/logging.py`
- Modify: `src/api/routers/chat.py`
- Modify: `src/main.py`
- Modify: `src/core/config.py`
- Modify: `.env.example`
- Create: `test/test_api_error_safety.py`
- Test: `test/test_app_routes.py`

**Interfaces:**
- Error JSON is exactly `{"code": <stable string>, "message": <fixed string>, "trace_id": <opaque id>}`.
- SSE error events add `type="error"` while retaining the same three fields.
- `X-Trace-ID` is returned for HTTP responses.

- [ ] **Step 1: Write REST/SSE/health RED tests with canaries**

Use:

```python
PHI_CANARY = "患者张三身份证110101199001011234::P05_CANARY"
DSN_CANARY = "postgresql://medical:P05_DB_SECRET@db/medical"
PATH_CANARY = r"C:\\secret\\patient.json"
```

Assert:

```python
assert set(body) == {"code", "message", "trace_id"}
assert body["code"] == "CHAT_INTERNAL_ERROR"
assert PHI_CANARY not in response.text
assert "Traceback" not in response.text
assert 'File "' not in response.text
```

For SSE, require one terminal `CHAT_STREAM_ERROR` event. For `/health/deps`, require a top-level trace ID and fixed dependency codes/messages with no exception text.

- [ ] **Step 2: Run and confirm RED**

Run: `.venv\Scripts\python.exe -m pytest test/test_api_error_safety.py test/test_app_routes.py -q`

- [ ] **Step 3: Implement one serializer and request trace ID**

- Register handlers for validation, HTTP, business, and unhandled exceptions.
- Do not forward `HTTPException.detail`, validation input, or `str(exc)`.
- Assign the opaque trace ID in middleware; log only the ID, method, route template, status, duration, and exception class.
- Disable FastAPI debug traceback responses by default.
- Sanitize all `/health/deps` failures to stable dependency codes.

- [ ] **Step 4: Run and confirm GREEN**

Run: `.venv\Scripts\python.exe -m pytest test/test_api_error_safety.py test/test_app_routes.py test/test_chat_knowledge_routing.py -q`

---

### Task P05-F: Trace/log allowlist and sentinel leak gate

**Files:**
- Modify: `src/agents/knowledge/trace_types.py`
- Modify: `src/infra/agent_trace.py`
- Modify: `scripts/replay_trace.py`
- Modify: `src/agents/workers/knowledge_agent.py`
- Modify: `src/agents/knowledge/react_runner.py`
- Modify: `src/agents/knowledge/audit.py`
- Modify: `src/agents/tools/store_tools.py`
- Modify: `src/agents/tools/worker_tools.py`
- Modify: `src/core/deps.py`
- Modify: `src/utils/jwt_utils.py`
- Modify: sensitive log statements found by the repository-wide audit under `src/agents/inquiry/` and `src/agents/knowledge/`
- Test: `test/test_agent_trace.py`
- Create: `test/test_log_redaction.py`

**Interfaces:**
- Persisted trace v2 allowlist: `schema_version`, `trace_id`, `step`, `node`, `tool_name`, `status`, `latency_ms`, `error_type`, `retry_count`, `fallback_from`, `evidence_count`, `event_code`, `ts`.
- Compatibility parameters may be accepted by `record()` but are discarded before constructing an event.

- [ ] **Step 1: Write trace/log RED tests**

```python
TRACE_ALLOWED_FIELDS = {...}
assert payload.keys() <= TRACE_ALLOWED_FIELDS
assert CANARY not in event_json
assert CANARY not in trace_file.read_text(encoding="utf-8")
assert CANARY not in format_trace(load_trace(...))
```

Capture Loguru and stdout for audit, store tools, auth/JWT, worker routing, middleware, and trace-write failures. Assert canaries, raw identifiers, tokens, DSNs, and local paths are absent while fixed event names remain.

- [ ] **Step 2: Run and confirm RED**

Run: `.venv\Scripts\python.exe -m pytest test/test_agent_trace.py test/test_log_redaction.py -q`

- [ ] **Step 3: Implement strict trace schema and low-cardinality logging**

- Remove raw IDs/thought/arguments/observation from `AgentTraceEvent`.
- Store `event_code` and `evidence_count` instead of free text.
- Map untrusted exception classes to a small internal error-type allowlist.
- Remove `print()` calls that expose content, queries, tokens, payloads, or identifiers.
- Replace payload-bearing log messages with fixed event names and counts/booleans.
- Do not log raw URL paths; use the matched route template or `<unmatched>`.

- [ ] **Step 4: Run and confirm GREEN**

Run: `.venv\Scripts\python.exe -m pytest test/test_agent_trace.py test/test_log_redaction.py test/test_knowledge_routing.py test/test_evidence_critic.py -q`

---

### Task P05-G: Canonical current status and evidence manifest

**Files:**
- Create: `docs/CURRENT_STATUS.md`
- Modify: `docs/resume-interview/README.md`
- Modify: `docs/resume-interview/03-project-story-bank.md`
- Modify: current roadmap/index documents that still claim to be the latest fact source
- Modify: `task_plan.md`
- Modify: `findings.md`
- Modify: `progress.md`

**Interfaces:**
- `docs/CURRENT_STATUS.md` is the single current fact source and contains the evidence manifest.
- New work IDs are unique (`P05-A`, `P6-CORE`, `P4-AB`, `P7-CORE`, `P4-C`, `P8`) instead of reusing generic phase numbers.

- [ ] **Step 1: Create the manifest**

Include for every claim: status, source path, test path, verification command, latest observed result, limitations, and next owner/work ID. Never copy a test count into other current documents; link back to this file.

- [ ] **Step 2: Remove cross-project material**

Delete the GMV/orders/AOV/conversion/refund table and `python -m app.eval.run_eval` claim from `03-project-story-bank.md`.

- [ ] **Step 3: Mark historical documents unambiguously**

Update indexes so all prior audits/roadmaps are historical inputs, not competing current status sources.

- [ ] **Step 4: Validate documentation**

Run:

```powershell
rg -n "GMV|AOV|conversion|refunds|app\.eval\.run_eval|阶段[0-9]+" docs/CURRENT_STATUS.md docs/resume-interview/03-project-story-bank.md docs/resume-interview/README.md
```

Expected: no cross-project matches and no reused generic stage IDs in current documents.

---

### Task P05-H: Fresh verification and independent review

**Files:**
- Update: `progress.md`
- Update: `docs/CURRENT_STATUS.md`

- [ ] **Step 1: Run focused safety suites**

Run all test files changed or created by P05-A through P05-F.

- [ ] **Step 2: Run full offline regression**

Run: `.venv\Scripts\python.exe -m pytest -q`

- [ ] **Step 3: Compile and scan**

```powershell
.venv\Scripts\python.exe -m compileall -q src scripts
rg -n "traceback\.format_exc|question=\{|answer=\{|前端传递的token|生成完成的token|保存长期记忆：|用户id：" src
git diff --check
```

- [ ] **Step 4: Sentinel artifact scan**

Generate tests' temporary trace/log output only; assert the canary is absent through automated tests. Do not scan or rewrite pre-existing user data under `data/` or `logs/` without explicit permission.

- [ ] **Step 5: Dispatch an independent final read-only reviewer**

The reviewer checks requirement coverage, privacy regressions, test quality, and scope creep from the final diff. Resolve all Critical/Important findings, rerun affected tests, then rerun the full suite.

- [ ] **Step 6: Record fresh evidence**

Update `docs/CURRENT_STATUS.md` and `progress.md` with exact commands, pass/fail counts, limitations, and the fact that no commit/push was made.
