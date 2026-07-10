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


def _stub_consultation_save(monkeypatch):
    async def _fake_save_consultation_record(**_kwargs):
        return 1

    monkeypatch.setattr(
        "src.agents.inquiry.db_queries.save_consultation_record",
        _fake_save_consultation_record,
    )


def _stub_patient_load(monkeypatch):
    calls = []

    async def _fake_load_patient_context(patient_id, db):
        calls.append((patient_id, db))
        return PatientContext(patient_id=str(patient_id) if patient_id is not None else None)

    monkeypatch.setattr(
        "src.agents.inquiry.db_queries.load_patient_context",
        _fake_load_patient_context,
    )
    return calls


def _memory_contents(context: PatientContext) -> list[str]:
    return [memory.content for memory in context.long_term_memories]


@pytest.mark.asyncio
async def test_inquiry_deps_holds_store(tmp_path):
    store = _make_store(tmp_path)
    deps = _make_deps(store)
    assert deps.store is store


def _handoff(disease="急性胃炎", conf=0.82, patient_id="42", session_id="s1"):
    return InquiryHandoffPayload(
        patient_id=patient_id,
        primary_disease=disease,
        primary_confidence=conf,
        department="消化内科",
        session_id=session_id,
    )


@pytest.mark.asyncio
async def test_save_record_writes_high_confidence(tmp_path, monkeypatch):
    _stub_consultation_save(monkeypatch)
    store = _make_store(tmp_path)
    deps = _make_deps(store)
    state = InquiryState(
        session_id="s1",
        confirmed_symptoms=["上腹痛", "反酸"],
        force_conclude=False,
        handoff_payload=_handoff(),
        patient_context=PatientContext(patient_id="42"),
    )
    await node_save_record(state, deps)

    hits = await store.asearch(("users", "42", "memories"), query="胃炎", limit=5)
    assert len(hits) == 1
    assert "急性胃炎" in hits[0].value["content"]
    assert hits[0].value["disease"] == "急性胃炎"
    assert hits[0].value["source"] == "inquiry"


@pytest.mark.asyncio
async def test_save_record_skips_low_confidence(tmp_path, monkeypatch):
    _stub_consultation_save(monkeypatch)
    store = _make_store(tmp_path)
    state = InquiryState(
        session_id="s2",
        confirmed_symptoms=["乏力"],
        force_conclude=False,
        handoff_payload=_handoff(conf=0.55, session_id="s2"),
        patient_context=PatientContext(patient_id="42"),
    )

    await node_save_record(state, _make_deps(store))

    hits = await store.asearch(("users", "42", "memories"), query="胃炎", limit=5)
    assert hits == []


@pytest.mark.asyncio
async def test_save_record_skips_force_conclude(tmp_path, monkeypatch):
    _stub_consultation_save(monkeypatch)
    store = _make_store(tmp_path)
    state = InquiryState(
        session_id="s3",
        confirmed_symptoms=["乏力"],
        force_conclude=True,
        handoff_payload=_handoff(conf=0.90, session_id="s3"),
        patient_context=PatientContext(patient_id="42"),
    )

    await node_save_record(state, _make_deps(store))

    hits = await store.asearch(("users", "42", "memories"), query="胃炎", limit=5)
    assert hits == []


@pytest.mark.asyncio
async def test_save_record_skips_anonymous_user(tmp_path, monkeypatch):
    _stub_consultation_save(monkeypatch)
    store = _make_store(tmp_path)
    state = InquiryState(
        session_id="s4",
        confirmed_symptoms=["上腹痛"],
        handoff_payload=_handoff(conf=0.90, patient_id=None, session_id="s4"),
        patient_context=PatientContext(patient_id=None),
    )

    result = await node_save_record(state, _make_deps(store))

    assert result == {"phase": InquiryPhase.END}
    hits = await store.asearch(("users", "42", "memories"), query="胃炎", limit=5)
    assert hits == []


@pytest.mark.asyncio
async def test_save_record_store_failure_does_not_abort(monkeypatch):
    _stub_consultation_save(monkeypatch)

    class FailingStore:
        calls = 0

        async def aput(self, *_args, **_kwargs):
            self.calls += 1
            raise RuntimeError("store unavailable")

    store = FailingStore()
    state = InquiryState(
        session_id="s5",
        confirmed_symptoms=["上腹痛"],
        handoff_payload=_handoff(conf=0.90, session_id="s5"),
        patient_context=PatientContext(patient_id="42"),
    )

    result = await node_save_record(state, _make_deps(store))

    assert store.calls == 1
    assert result == {"phase": InquiryPhase.END}


def test_memory_identity_preserves_string_user_id():
    context = PatientContext(patient_id="user-0042")
    handoff = _handoff(patient_id="user-0042")

    assert context.patient_id == "user-0042"
    assert handoff.patient_id == "user-0042"


@pytest.mark.asyncio
async def test_load_context_recalls_merges_and_weights(tmp_path, monkeypatch):
    db_calls = _stub_patient_load(monkeypatch)
    backing_store = _make_store(tmp_path)
    await backing_store.aput(
        ("users", "0042", "memories"),
        "inquiry_previous",
        {
            "content": "既往问诊结论：急性胃炎（置信度0.82），主诉症状：上腹痛",
            "disease": "急性胃炎",
            "confidence": 0.82,
            "source": "inquiry",
        },
    )

    class RecordingStore:
        last_query = None

        async def asearch(self, namespace, *, query, limit):
            self.last_query = query
            return await backing_store.asearch(namespace, query=query, limit=limit)

    store = RecordingStore()
    state = InquiryState(
        session_id="new-session",
        round=0,
        messages=[
            HumanMessage(content="之前只是普通感冒"),
            HumanMessage(content="我胃炎又犯了"),
        ],
        patient_context=PatientContext(
            patient_id="0042",
            long_term_memories=["用户对青霉素过敏"],
        ),
    )

    result = await node_load_context(state, _make_deps(store))
    context = result["patient_context"]

    assert db_calls == [(42, None)]
    assert context.patient_id == "0042"
    assert store.last_query == "我胃炎又犯了"
    assert _memory_contents(context)[0] == "用户对青霉素过敏"
    assert any("急性胃炎" in memory for memory in _memory_contents(context))

    candidates = [
        CandidateDisease(
            name="急性胃炎",
            base_confidence=0.50,
            all_symptoms=["上腹痛"],
        )
    ]
    weighted = apply_context_weights(candidates, context, denied_symptoms=[])
    assert weighted[0].confidence == 0.60


@pytest.mark.asyncio
async def test_load_context_store_failure_keeps_existing_memory(monkeypatch):
    _stub_patient_load(monkeypatch)

    class FailingStore:
        calls = 0

        async def asearch(self, *_args, **_kwargs):
            self.calls += 1
            raise RuntimeError("store unavailable")

    store = FailingStore()
    state = InquiryState(
        session_id="s6",
        round=0,
        messages=[HumanMessage(content="我胃痛")],
        patient_context=PatientContext(
            patient_id="42",
            long_term_memories=["既有记忆"],
        ),
    )

    result = await node_load_context(state, _make_deps(store))

    assert store.calls == 1
    assert _memory_contents(result["patient_context"]) == ["既有记忆"]


@pytest.mark.asyncio
async def test_load_context_filters_irrelevant_memory(tmp_path, monkeypatch):
    _stub_patient_load(monkeypatch)
    store = _make_store(tmp_path)
    await store.aput(
        ("users", "42", "memories"),
        "inquiry_gastritis",
        {"content": "既往问诊结论：急性胃炎", "source": "inquiry"},
    )
    state = InquiryState(
        session_id="s7",
        round=0,
        messages=[HumanMessage(content="我只是感冒发烧")],
        patient_context=PatientContext(patient_id="42"),
    )

    result = await node_load_context(state, _make_deps(store))

    assert result["patient_context"].long_term_memories == []


@pytest.mark.asyncio
async def test_memory_loop_write_then_next_session_recall(tmp_path, monkeypatch):
    _stub_consultation_save(monkeypatch)
    db_calls = _stub_patient_load(monkeypatch)
    store = _make_store(tmp_path)
    previous = InquiryState(
        session_id="previous",
        confirmed_symptoms=["上腹痛", "反酸"],
        handoff_payload=_handoff(
            patient_id="0042",
            session_id="previous",
            conf=0.82,
        ),
        patient_context=PatientContext(patient_id="0042"),
    )

    await node_save_record(previous, _make_deps(store))
    saved = await store.aget(
        ("users", "0042", "memories"),
        "inquiry_previous",
    )

    current = InquiryState(
        session_id="current",
        round=0,
        messages=[HumanMessage(content="最近胃炎又犯了")],
        patient_context=PatientContext(patient_id="0042"),
    )
    result = await node_load_context(current, _make_deps(store))
    context = result["patient_context"]
    candidates = [
        CandidateDisease(
            name="急性胃炎",
            base_confidence=0.50,
            all_symptoms=["上腹痛"],
        )
    ]

    weighted = apply_context_weights(candidates, context, denied_symptoms=[])

    assert saved is not None
    assert context.patient_id == "0042"
    assert db_calls == [(42, None)]
    assert any("急性胃炎" in memory for memory in _memory_contents(context))
    assert weighted[0].confidence == 0.60
    assert await store.aget(("users", "42", "memories"), "inquiry_previous") is None


@pytest.mark.asyncio
async def test_load_context_isolates_user_namespaces(tmp_path, monkeypatch):
    _stub_patient_load(monkeypatch)
    store = _make_store(tmp_path)
    await store.aput(
        ("users", "other-user", "memories"),
        "inquiry_private",
        {"content": "既往问诊结论：急性胃炎"},
    )
    state = InquiryState(
        session_id="s8",
        round=0,
        messages=[HumanMessage(content="胃炎")],
        patient_context=PatientContext(patient_id="42"),
    )

    result = await node_load_context(state, _make_deps(store))

    assert result["patient_context"].long_term_memories == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("user_id", "message"),
    [(None, "胃炎又犯了"), ("42", "   ")],
)
async def test_load_context_skips_store_without_identity_or_query(
    user_id,
    message,
    monkeypatch,
):
    _stub_patient_load(monkeypatch)

    class RecordingStore:
        calls = 0

        async def asearch(self, *_args, **_kwargs):
            self.calls += 1
            return []

    store = RecordingStore()
    state = InquiryState(
        session_id="s9",
        round=0,
        messages=[HumanMessage(content=message)],
        patient_context=PatientContext(
            patient_id=user_id,
            long_term_memories=["既有记忆"],
        ),
    )

    result = await node_load_context(state, _make_deps(store))

    assert store.calls == 0
    assert _memory_contents(result["patient_context"]) == ["既有记忆"]


@pytest.mark.asyncio
async def test_load_context_non_numeric_user_skips_patient_lookup(monkeypatch):
    db_calls = _stub_patient_load(monkeypatch)

    class EmptyStore:
        async def asearch(self, *_args, **_kwargs):
            return []

    state = InquiryState(
        session_id="s10",
        round=0,
        messages=[HumanMessage(content="胃痛")],
        patient_context=PatientContext(patient_id="user-42"),
    )

    result = await node_load_context(state, _make_deps(EmptyStore()))

    assert db_calls == [(None, None)]
    assert result["patient_context"].patient_id == "user-42"


def test_episodic_memory_bonus_decays_by_half_life():
    from src.agents.inquiry.state import LongTermMemory

    now = 2_000_000_000.0
    cases = [
        (0, 0.60),
        (180, 0.55),
        (360, 0.525),
        (-180, 0.60),
    ]

    for age_days, expected in cases:
        context = PatientContext(
            long_term_memories=[
                LongTermMemory(
                    content="既往问诊结论：急性胃炎",
                    timestamp=now - age_days * 86_400,
                    source="inquiry",
                    memory_type="episodic",
                )
            ]
        )
        candidates = [
            CandidateDisease(name="急性胃炎", base_confidence=0.50)
        ]

        weighted = apply_context_weights(
            candidates,
            context,
            denied_symptoms=[],
            now_ts=now,
        )

        assert weighted[0].confidence == expected


def test_semantic_and_legacy_memories_do_not_decay():
    from src.agents.inquiry.state import LongTermMemory

    now = 2_000_000_000.0
    old_timestamp = now - 20 * 365 * 86_400
    memories = [
        LongTermMemory(
            content="确诊慢性胃炎",
            timestamp=old_timestamp,
            source="manual",
            memory_type="semantic",
        ),
        "用户曾确认患有慢性胃炎",
    ]

    for memory in memories:
        context = PatientContext(long_term_memories=[memory])
        candidates = [
            CandidateDisease(name="慢性胃炎", base_confidence=0.50)
        ]

        weighted = apply_context_weights(
            candidates,
            context,
            denied_symptoms=[],
            now_ts=now,
        )

        assert weighted[0].confidence == 0.60


def test_memory_bonus_uses_strongest_matching_memory_only():
    from src.agents.inquiry.state import LongTermMemory

    now = 2_000_000_000.0
    context = PatientContext(
        long_term_memories=[
            LongTermMemory(
                content="既往问诊结论：急性胃炎",
                timestamp=now - 360 * 86_400,
                source="inquiry",
                memory_type="episodic",
            ),
            LongTermMemory(
                content="近期问诊结论：急性胃炎",
                timestamp=now,
                source="inquiry",
                memory_type="episodic",
            ),
        ]
    )
    candidates = [CandidateDisease(name="急性胃炎", base_confidence=0.50)]

    weighted = apply_context_weights(
        candidates,
        context,
        denied_symptoms=[],
        now_ts=now,
    )

    assert weighted[0].confidence == 0.60


def test_patient_context_migrates_legacy_serialized_state():
    from src.agents.inquiry.state import LongTermMemory

    context = PatientContext.model_validate(
        {
            "patient_id": 42,
            "long_term_memories": [
                "用户对青霉素过敏",
                {
                    "content": "既往问诊结论：急性胃炎",
                    "timestamp": 1_900_000_000.0,
                    "source": "inquiry",
                },
            ],
        }
    )
    handoff = InquiryHandoffPayload.model_validate({"patient_id": 42})

    assert context.patient_id == "42"
    assert handoff.patient_id == "42"
    assert all(isinstance(memory, LongTermMemory) for memory in context.long_term_memories)
    assert context.long_term_memories[0].memory_type == "semantic"
    assert context.long_term_memories[1].memory_type == "episodic"

    restored = PatientContext.model_validate_json(context.model_dump_json())
    assert restored == context


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_value",
    [
        {
            "content": "既往问诊结论：急性胃炎",
            "timestamp": float("nan"),
            "source": "inquiry",
        },
        {
            "content": "既往问诊结论：急性胃炎",
            "confidence": 1.5,
            "source": "inquiry",
        },
    ],
)
async def test_load_context_skips_corrupt_memory(bad_value, monkeypatch):
    _stub_patient_load(monkeypatch)

    class Hit:
        score = 1.0
        value = bad_value

    class CorruptStore:
        async def asearch(self, *_args, **_kwargs):
            return [Hit()]

    state = InquiryState(
        session_id="corrupt-memory",
        round=0,
        messages=[HumanMessage(content="胃炎")],
        patient_context=PatientContext(patient_id="42"),
    )

    result = await node_load_context(state, _make_deps(CorruptStore()))

    assert result["patient_context"].long_term_memories == []
