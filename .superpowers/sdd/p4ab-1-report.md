# P4-AB Task 1 Report

## Status

- Agent proposed status: `candidate_pass`
- Base: `b7b3592b034e28467deb11665e458288eb5c5102`
- Commit: 本报告随任务的单一提交一同提交；最终 SHA 在提交后回执中记录（Git 对象不能自包含自身 SHA）。

## Files

- Created `src/agents/knowledge/critic_models.py`
- Modified `src/agents/knowledge/tool_specs.py`
- Modified `src/agents/knowledge/tool_executor.py`
- Created `test/test_critic_models.py`
- Modified `test/test_tool_registry.py`
- Modified `test/test_react_runner.py`（主代理显式授权的正证据 fixture 迁移）
- Modified `test/test_evidence_critic.py`（主代理显式授权的正证据 fixture 迁移）
- Created `.superpowers/sdd/p4ab-1-report.md`

## RED / GREEN Evidence

Interpreter: `C:\Users\stackflow\AppData\Local\Temp\tiangong-main-p6-1783770501763\Scripts\python.exe`

1. Initial contract/transport RED:

   ```powershell
   python -m pytest test/test_critic_models.py::test_critic_contract_module_is_available test/test_tool_registry.py::test_executor_preserves_packet_identity_content_and_safety_code -q
   ```

   Result: `2 failed` because `critic_models` and packet transport did not exist.

2. Strict serialization RED -> GREEN:

   ```powershell
   python -m pytest test/test_critic_models.py::test_access_context_dump_round_trips_under_strict_contract -q
   ```

   Results: first `1 failed` (`is_authorized` computed field was rejected as extra on round-trip), then `1 passed` after making authorization a read-only property.

3. Immutability and structured raw content RED -> GREEN:

   ```powershell
   python -m pytest test/test_critic_models.py::test_evidence_packet_cannot_be_mutated_to_masquerade_as_raw test/test_critic_models.py::test_evidence_packet_preserves_structured_graph_and_sql_content -q
   ```

   Results: first `3 failed`, then `3 passed` after freezing packet/access context and accepting strict non-empty string/dict/list content.

4. Explicit-empty structured content RED -> GREEN:

   ```powershell
   python -m pytest test/test_critic_models.py::test_evidence_packet_rejects_empty_structured_content -q
   ```

   Results: first `2 failed`, then `2 passed` after rejecting empty dict/list packets.

5. Focused final GREEN:

   ```powershell
   python -m pytest test/test_critic_models.py test/test_tool_registry.py -q
   ```

   Result: `53 passed in 0.23s`.

6. P0.5 migration evidence and final GREEN:

   ```powershell
   python -m pytest test/test_react_runner.py test/test_evidence_critic.py test/test_agent_trace.py -q
   ```

   Initial result: `3 failed, 35 passed`; all failures were positive `evidence_count=1` fixtures becoming fail-closed under the new contract. After the explicitly authorized fixture-only migration to minimal real packets: `38 passed in 1.39s`.

7. Compile validation:

   ```powershell
   python -m compileall -q src/agents/knowledge/critic_models.py src/agents/knowledge/tool_specs.py src/agents/knowledge/tool_executor.py test/test_critic_models.py test/test_tool_registry.py test/test_react_runner.py test/test_evidence_critic.py
   ```

   Result: exit code `0`.

8. Staged diff validation:

   ```powershell
   git diff --cached --check -- src/agents/knowledge/critic_models.py src/agents/knowledge/tool_specs.py src/agents/knowledge/tool_executor.py test/test_critic_models.py test/test_tool_registry.py test/test_react_runner.py test/test_evidence_critic.py .superpowers/sdd/p4ab-1-report.md
   ```

   Result: exit code `0`; `git diff --cached --name-only` listed exactly the eight explicitly authorized paths.

## Compatibility Decisions

- `evidence=None` and no count remains legacy unknown; plain string/dict/list handlers keep this state.
- `evidence=[]` derives count `0`; legacy `evidence_count=0` normalizes to explicit `[]`.
- Non-empty packets derive count from list length; a supplied mismatch raises `ValueError`.
- A positive legacy count without packets remains structurally unknown and cannot satisfy `has_evidence`.
- `has_evidence` requires `ok=True` and at least one non-generated packet; generated-only lists stay fail-closed.
- `ToolPayload` keeps `evidence_count` as its second field to preserve old positional construction, while adding packet and safety-code fields after it.
- Evidence packet/access context are frozen so generated/raw pairing, stable IDs and authorization provenance cannot be changed after validation.
- Packet content accepts non-empty `str`, `dict`, or `list`, preserving document, graph and SQL raw structures without permitting an empty structure to masquerade as evidence.
- `retrieval_retry_used: bool` represents the Critic request retry state, as confirmed by the main agent.

## Self-review

- Checked every binding contract item against models, normalization, executor transport and tests.
- No logging or tracing was added; executor transports packet objects, content objects and safety codes without reconstruction.
- Existing timeout, retry, fallback and failure isolation behavior remains covered by the focused registry suite.
- Two read-only review findings were fixed with new RED tests: mutable packets and structured raw content; a final empty-container finding was also fixed fail-closed.
- Test fixture edits outside the original owned list were limited to the exact positive-count migration explicitly authorized by the main agent; zero-evidence/legacy fixtures and assertions were not relaxed.

## Concerns

- Existing production tool adapters still emit positive count-only payloads. They intentionally remain fail-closed until the separate adapter migration task supplies real packets.
- This task does not integrate the new Critic contracts into Runner gating or implement tool adapters, per scope.
- No push, PR, release, dependency upgrade, external service call, or unrelated workspace cleanup was performed.
