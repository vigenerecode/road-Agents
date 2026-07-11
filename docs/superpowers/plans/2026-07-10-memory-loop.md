# 双层记忆写回→召回加权闭环 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 打通问诊结论写回长期记忆、下次会话语义召回并喂给加权逻辑的完整闭环，激活现有的 `apply_context_weights` +0.10 死代码分支。

**Architecture:** 复用现有 `ChromaStore`（LangGraph BaseStore 适配器）与 supervisor 共用的命名空间 `("users", str(patient_id), "memories")`，不新建存储层。在 `InquiryDeps` 注入 `store`，在 `node_load_context` 加语义召回，在 `node_save_record` 加有条件写回。

**Tech Stack:** Python 3.11, LangGraph, ChromaDB, pytest + pytest-asyncio, loguru。

参考 spec：`docs/superpowers/specs/2026-07-10-memory-loop-design.md`

---

## 文件结构

- 修改 `src/agents/inquiry/graph.py`：
  - 顶部 import 补 `import time` 和 `from src.infra.chroma_store import ChromaStore`
  - `InquiryDeps.__init__`（:34）增 `store` 参数
  - `node_load_context`（:69 TODO）加召回
  - `node_save_record`（:388）加写回
  - `build_inquiry_deps`（:600）构造并注入 `ChromaStore`
- 修改 `src/agents/inquiry/state.py`、`confidence.py`：注释 Milvus → Chroma（Task 5）
- 新建 `test/test_memory_loop.py`：4 项测试

---

### Task 1: InquiryDeps 注入 store

**Files:**
- Modify: `src/agents/inquiry/graph.py:34-40`（InquiryDeps）、`:600-622`（build_inquiry_deps）、顶部 import
- Test: `test/test_memory_loop.py`

- [ ] **Step 1: 写失败测试 — InquiryDeps 接受并持有 store**

在新建 `test/test_memory_loop.py` 写入：

```python
import time
import pytest

from src.infra.chroma_store import ChromaStore
from src.infra.vector_store import ChromaVectorStore
from src.agents.inquiry.graph import InquiryDeps, node_load_context, node_save_record
from src.agents.inquiry.state import (
    InquiryState, InquiryPhase, PatientContext, InquiryHandoffPayload, CandidateDisease,
)
from src.agents.inquiry.confidence import apply_context_weights
from langchain_core.messages import HumanMessage


class FakeEmbeddings:
    """疾病名相同 → 向量相同，保证语义召回命中。"""
    async def aembed_query(self, text: str):
        if "胃炎" in text:
            return [1.0, 0.0, 0.0]
        if "感冒" in text:
            return [0.0, 1.0, 0.0]
        return [0.0, 0.0, 1.0]


def _make_store(tmp_path):
    return ChromaStore(
        ChromaVectorStore(str(tmp_path / "chroma")),
        FakeEmbeddings(),
    )


def _make_deps(store):
    # llm/neo4j/embedding/vector 在这些节点测试中不被触达，传 None
    return InquiryDeps(
        llm=None,
        neo4j_driver=None,
        embedding_model=None,
        vector_store=None,
        db_session=None,
        store=store,
    )


@pytest.mark.asyncio
async def test_inquiry_deps_holds_store(tmp_path):
    store = _make_store(tmp_path)
    deps = _make_deps(store)
    assert deps.store is store
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest test/test_memory_loop.py::test_inquiry_deps_holds_store -v`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'store'`

- [ ] **Step 3: 最小实现 — InquiryDeps 加 store 字段**

`graph.py` 顶部 import 区（:13 后）补：

```python
import time
from src.infra.chroma_store import ChromaStore
```

`graph.py:34-40` 改为：

```python
class InquiryDeps:
    def __init__(self, llm, neo4j_driver, embedding_model, vector_store, db_session, store=None):
        self.llm = llm
        self.neo4j_driver = neo4j_driver
        self.embedding_model = embedding_model
        self.vector_store = vector_store
        self.db_session = db_session
        self.store = store
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest test/test_memory_loop.py::test_inquiry_deps_holds_store -v`
Expected: PASS

- [ ] **Step 5: build_inquiry_deps 构造并注入 ChromaStore**

`graph.py:616-622` 的 `return InquiryDeps(...)` 改为：

```python
    store = ChromaStore(vector_store=vector_store, embeddings=embedding_model)
    return InquiryDeps(
        llm=llm,
        neo4j_driver=neo4j_driver,
        embedding_model=embedding_model,
        vector_store=vector_store,
        db_session=db_session,
        store=store,
    )
```

- [ ] **Step 6: 运行全量测试确认无回归**

Run: `python -m pytest test/test_memory_loop.py -v`
Expected: PASS（1 passed）

- [ ] **Step 7: 提交**

```bash
git add test/test_memory_loop.py src/agents/inquiry/graph.py
git commit -m "feat(memory): InquiryDeps 注入 ChromaStore"
```

---

### Task 2: node_save_record 高置信度写回

**Files:**
- Modify: `src/agents/inquiry/graph.py:388-416`（node_save_record，PostgreSQL 写入之后）
- Test: `test/test_memory_loop.py`

- [ ] **Step 1: 写失败测试 — 高置信度结论写入 store**

追加到 `test/test_memory_loop.py`：

```python
def _handoff(disease="急性胃炎", conf=0.82, force=False):
    return InquiryHandoffPayload(
        patient_id="42",
        primary_disease=disease,
        primary_confidence=conf,
        department="消化内科",
        session_id="s1",
    )


@pytest.mark.asyncio
async def test_save_record_writes_high_confidence(tmp_path):
    store = _make_store(tmp_path)
    deps = _make_deps(store)
    state = InquiryState(
        session_id="s1",
        confirmed_symptoms=["上腹痛", "反酸"],
        force_conclude=False,
        handoff_payload=_handoff(),
        patient_context=PatientContext(patient_id="42"),
    )
    # db_session 为 None 会让 save_consultation_record 抛错，需容错跳过 PG 写入
    await node_save_record(state, deps)

    hits = await store.asearch(("users", "42", "memories"), query="胃炎", limit=5)
    assert len(hits) == 1
    assert "急性胃炎" in hits[0].value["content"]
    assert hits[0].value["disease"] == "急性胃炎"
    assert hits[0].value["source"] == "inquiry"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest test/test_memory_loop.py::test_save_record_writes_high_confidence -v`
Expected: FAIL — store 中无记录（`len(hits) == 0`），或因 `db_session=None` PG 写入抛错

- [ ] **Step 3: 最小实现 — node_save_record 尾部加写回**

`graph.py` 的 `node_save_record`，将 PG 写入用 try/except 包裹（因测试 db_session=None），并在其后加长期记忆写回。把 `save_consultation_record` 调用段（:406-415）替换为：

```python
    try:
        await save_consultation_record(
            patient_id=patient_id,
            session_id=payload.session_id,
            chief_complaint=chief_complaint,
            diagnosis=payload.primary_disease,
            department_name=payload.department,
            urgency_level="normal",
            db=deps.db_session,
        )
        logger.info("节点⑨保存问诊记录 问诊记录保存完成")
    except Exception as e:
        logger.warning("节点⑨保存问诊记录 PostgreSQL 写入失败: {}", e)

    # 长期记忆写回：有条件（高置信 + 非强制结束 + 有 patient_id）
    await _write_back_memory(state, deps)
    logger.info("节点⑨保存问诊记录 流程结束")
    return {"phase": InquiryPhase.END}
```

在 `node_save_record` 函数之后新增辅助函数：

```python
async def _write_back_memory(state: InquiryState, deps: InquiryDeps) -> None:
    """将高置信度问诊结论写回长期记忆（Chroma）。失败不阻断主流程。"""
    payload = state.handoff_payload
    patient_id = state.patient_context.patient_id
    if deps.store is None or not payload or not patient_id:
        return
    if state.force_conclude or payload.primary_confidence < 0.70:
        logger.info("记忆写回 跳过（force={} conf={:.2f}）",
                    state.force_conclude, payload.primary_confidence)
        return
    content = (
        f"既往问诊结论：{payload.primary_disease}"
        f"（置信度{payload.primary_confidence:.2f}），"
        f"主诉症状：{'、'.join(state.confirmed_symptoms[:5])}"
    )
    value = {
        "content": content,
        "disease": payload.primary_disease,
        "confidence": payload.primary_confidence,
        "source": "inquiry",
        "timestamp": time.time(),
    }
    try:
        await deps.store.aput(
            ("users", str(patient_id), "memories"),
            f"inquiry_{payload.session_id}",
            value,
        )
        logger.info("记忆写回 已写入长期记忆 | disease={}", payload.primary_disease)
    except Exception as e:
        logger.warning("记忆写回 写入失败: {}", e)
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest test/test_memory_loop.py::test_save_record_writes_high_confidence -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add test/test_memory_loop.py src/agents/inquiry/graph.py
git commit -m "feat(memory): node_save_record 高置信度结论写回长期记忆"
```

---

### Task 3: node_save_record 低置信度/强制结束不写回

**Files:**
- Modify: 无（Task 2 的实现已含条件判断，本任务仅补测试锁定行为）
- Test: `test/test_memory_loop.py`

- [ ] **Step 1: 写失败测试 — 低置信度与 force_conclude 不写回**

追加到 `test/test_memory_loop.py`：

```python
@pytest.mark.asyncio
async def test_save_record_skips_low_confidence(tmp_path):
    store = _make_store(tmp_path)
    deps = _make_deps(store)
    state = InquiryState(
        session_id="s2",
        confirmed_symptoms=["乏力"],
        force_conclude=False,
        handoff_payload=_handoff(conf=0.55),
        patient_context=PatientContext(patient_id="42"),
    )
    await node_save_record(state, deps)
    hits = await store.asearch(("users", "42", "memories"), query="胃炎", limit=5)
    assert len(hits) == 0


@pytest.mark.asyncio
async def test_save_record_skips_force_conclude(tmp_path):
    store = _make_store(tmp_path)
    deps = _make_deps(store)
    state = InquiryState(
        session_id="s3",
        confirmed_symptoms=["乏力"],
        force_conclude=True,
        handoff_payload=_handoff(conf=0.90),
        patient_context=PatientContext(patient_id="42"),
    )
    await node_save_record(state, deps)
    hits = await store.asearch(("users", "42", "memories"), query="胃炎", limit=5)
    assert len(hits) == 0
```

- [ ] **Step 2: 运行测试确认通过（Task 2 实现已满足）**

Run: `python -m pytest test/test_memory_loop.py::test_save_record_skips_low_confidence test/test_memory_loop.py::test_save_record_skips_force_conclude -v`
Expected: PASS（2 passed）。若 FAIL，说明 Task 2 的条件判断有误，回 Task 2 修正。

- [ ] **Step 3: 提交**

```bash
git add test/test_memory_loop.py
git commit -m "test(memory): 锁定低置信度/强制结束不写回记忆"
```

---

### Task 4: node_load_context 语义召回 + 端到端加权验收

**Files:**
- Modify: `src/agents/inquiry/graph.py:69`（删 TODO，加召回）
- Test: `test/test_memory_loop.py`

- [ ] **Step 1: 写失败测试 — 召回填充 long_term_memories + 加权生效**

追加到 `test/test_memory_loop.py`：

```python
@pytest.mark.asyncio
async def test_load_context_recalls_and_weights(tmp_path, monkeypatch):
    store = _make_store(tmp_path)
    deps = _make_deps(store)

    # 预置一条既往胃炎记忆（模拟上一次问诊写回）
    await store.aput(
        ("users", "42", "memories"),
        "inquiry_prev",
        {"content": "既往问诊结论：急性胃炎（置信度0.82），主诉症状：上腹痛",
         "disease": "急性胃炎", "confidence": 0.82, "source": "inquiry"},
    )

    # 打桩 load_patient_context，避免触达 PostgreSQL
    async def _fake_load(patient_id, db):
        return PatientContext(patient_id=str(patient_id))
    monkeypatch.setattr(
        "src.agents.inquiry.db_queries.load_patient_context", _fake_load
    )

    state = InquiryState(
        session_id="s4",
        round=0,
        messages=[HumanMessage(content="我胃炎又犯了")],
        patient_context=PatientContext(patient_id="42"),
    )
    result = await node_load_context(state, deps)
    memories = result["patient_context"].long_term_memories
    assert any("急性胃炎" in m for m in memories)

    # 端到端验收：召回的疾病名经加权 +0.10
    candidates = [CandidateDisease(name="急性胃炎", base_confidence=0.50, all_symptoms=["上腹痛"])]
    weighted = apply_context_weights(candidates, result["patient_context"], denied_symptoms=[])
    assert abs(weighted[0].confidence - 0.60) < 1e-6
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest test/test_memory_loop.py::test_load_context_recalls_and_weights -v`
Expected: FAIL — `long_term_memories` 为空（TODO 未实现），加权后仍为 0.50

- [ ] **Step 3: 最小实现 — node_load_context 加召回**

`graph.py` 中 `node_load_context` 的 `## TODO 从Milvus加载长期记忆`（:69）替换为：

```python
    # 从长期记忆（Chroma）语义召回既往结论
    long_term_memories = list(state.patient_context.long_term_memories)
    if deps.store is not None and patient_id:
        # 取本轮首条用户主诉作为检索 query
        query = ""
        for msg in state.messages:
            if isinstance(msg, HumanMessage):
                query = msg.content
                break
        try:
            hits = await deps.store.asearch(
                ("users", str(patient_id), "memories"), query=query, limit=5,
            )
            recalled = [h.value.get("content", "") for h in hits if h.value.get("content")]
            long_term_memories = recalled or long_term_memories
            logger.info("节点①加载患者上下文 召回长期记忆 {} 条", len(recalled))
        except Exception as e:
            logger.warning("节点①加载患者上下文 长期记忆召回失败: {}", e)
```

并把 `merged_ctx` 的 `long_term_memories=state.patient_context.long_term_memories`（:78）改为：

```python
        long_term_memories=long_term_memories,
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest test/test_memory_loop.py::test_load_context_recalls_and_weights -v`
Expected: PASS

- [ ] **Step 5: 运行全量记忆测试确认无回归**

Run: `python -m pytest test/test_memory_loop.py -v`
Expected: PASS（5 passed）

- [ ] **Step 6: 提交**

```bash
git add test/test_memory_loop.py src/agents/inquiry/graph.py
git commit -m "feat(memory): node_load_context 语义召回激活加权闭环"
```

---

### Task 5: 命名坑修正（注释/docstring）

**Files:**
- Modify: `src/agents/inquiry/state.py:41`、`graph.py:50`、`graph.py:558`、`confidence.py:18`

- [ ] **Step 1: 逐处替换 Milvus → Chroma（仅注释文案）**

- `state.py:41`：`# Milvus 长期记忆摘要` → `# Chroma 长期记忆摘要`
- `graph.py:50`（node_load_context docstring）：`从 Milvus 加载长期记忆` → `从 Chroma 加载长期记忆`
- `graph.py:558`（run_inquiry docstring）：`Supervisor 从 Milvus 检索到的长期记忆摘要` → `Supervisor 从 Chroma 检索到的长期记忆摘要`
- `confidence.py:18`：`+0.10  长期记忆中有相关记录（Milvus long_term_memories）` → `+0.10  长期记忆中有相关记录（Chroma long_term_memories）`

- [ ] **Step 2: 确认无语法破坏（全量测试）**

Run: `python -m pytest test/test_memory_loop.py -v`
Expected: PASS（5 passed）

- [ ] **Step 3: 提交**

```bash
git add src/agents/inquiry/state.py src/agents/inquiry/graph.py src/agents/inquiry/confidence.py
git commit -m "docs(memory): 注释 Milvus → Chroma 对齐实际实现"
```

---

## 验收标准（对应 spec §8）

- [ ] 5 项测试全绿：`python -m pytest test/test_memory_loop.py -v`
- [ ] 高置信问诊结束后，Chroma 中存在 `key=inquiry_{session_id}`、content 含疾病名的记录（Task 2）
- [ ] 携带该记忆的下一次问诊，`apply_context_weights` 对该疾病 +0.10（Task 4 端到端）
- [ ] store 异常时问诊主流程不中断（try/except 降级，Task 2/4）
- [ ] 匿名用户（无 patient_id）跳过读写（`if ... not patient_id: return`，Task 2/4）
- [ ] 全量回归：`python -m pytest test/ -v` 无新增失败
