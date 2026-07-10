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
