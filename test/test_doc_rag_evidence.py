import pytest
from langchain_core.messages import AIMessage

from src.agents.knowledge import doc_rag, graph_rag, nl2sql, prescription_review
from src.agents.knowledge.doc_rag import search_docs_with_evidence
from src.agents.knowledge.safety import INSUFFICIENT_EVIDENCE_MESSAGE
from src.agents.knowledge.tool_registry_factory import build_tool_registry
from src.agents.knowledge.tool_specs import ToolPayload
from src.agents.knowledge.tools import KnowledgeDeps


class FakeEmbeddings:
    async def aembed_query(self, _question: str) -> list[float]:
        return [1.0, 0.0]


class EmptyVectorStore:
    def search(self, **_kwargs):
        return []


class FailIfCalledLLM:
    async def ainvoke(self, _messages):
        raise AssertionError("零命中时不应调用生成模型")


class BackendFailingVectorStore:
    def search(self, **_kwargs):
        raise RuntimeError("vector backend unavailable")


class GraphScriptLLM:
    async def ainvoke(self, _messages):
        return AIMessage(content=(
            '{"diseases": [], "symptoms": [], "drugs": [], '
            '"departments": [], "checks": []}'
        ))


class FailingGraphSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def run(self, _cypher):
        raise RuntimeError("graph backend unavailable")


class FailingGraphDriver:
    def session(self):
        return FailingGraphSession()


class GraphResult:
    async def data(self):
        return [{"source": "graph evidence"}]


class WorkingGraphSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def run(self, _cypher):
        return GraphResult()


class WorkingGraphDriver:
    def session(self):
        return WorkingGraphSession()


async def test_doc_search_marks_no_hits_as_explicit_empty_evidence():
    payload = await search_docs_with_evidence(
        question="高血压指南",
        embedding_model=FakeEmbeddings(),
        vector_store=EmptyVectorStore(),
        llm=FailIfCalledLLM(),
        use_hyde=False,
    )

    assert payload.content == "当前知识库中未找到与您问题相关的文档内容。"
    assert payload.evidence_count == 0


async def test_doc_backend_failure_is_not_reported_as_empty_evidence():
    with pytest.raises(RuntimeError, match="vector backend unavailable"):
        await search_docs_with_evidence(
            question="高血压指南",
            embedding_model=FakeEmbeddings(),
            vector_store=BackendFailingVectorStore(),
            llm=FailIfCalledLLM(),
            use_hyde=False,
        )


async def test_graph_search_marks_no_records_as_explicit_empty_evidence(monkeypatch):
    async def empty_graph(*_args, **_kwargs):
        return []

    monkeypatch.setattr(graph_rag, "search_graph_raw", empty_graph)

    payload = await graph_rag.search_graph_with_evidence(
        question="高血压相关药物",
        neo4j_driver=object(),
        llm=FailIfCalledLLM(),
    )

    assert payload.content == "知识图谱中未找到与您问题相关的信息。"
    assert payload.evidence_count == 0


async def test_graph_backend_failure_is_not_reported_as_empty_evidence():
    payload = await graph_rag.search_graph_with_evidence(
        question="高血压相关药物",
        neo4j_driver=FailingGraphDriver(),
        llm=GraphScriptLLM(),
    )

    assert payload.evidence == []
    assert payload.evidence_count == 0
    assert payload.safety_code == "GRAPH_RETRIEVAL_FAILED"


async def test_registry_falls_back_when_doc_raw_backend_fails():
    deps = KnowledgeDeps(
        llm=GraphScriptLLM(),
        embedding_model=FakeEmbeddings(),
        vector_store=BackendFailingVectorStore(),
        neo4j_driver=WorkingGraphDriver(),
        user_id="u1",
        role="patient",
    )
    registry = build_tool_registry(deps)

    result = await registry.dispatch(
        "doc_rag_search",
        {"question": "高血压指南"},
    )

    assert result.ok is True
    assert result.fallback_from == "doc_rag_search"
    assert result.tool_name == "graph_rag_search"
    assert result.evidence_count == 1


async def test_nl2sql_no_rows_is_explicit_empty_evidence(monkeypatch):
    async def no_rows(*_args, **_kwargs):
        return "未查询到相关数据。", "SELECT 1"

    monkeypatch.setattr(nl2sql, "_search_sql_raw_with_sql", no_rows)

    payload = await nl2sql.search_sql_with_evidence(
        question="统计问题",
        llm=FailIfCalledLLM(),
        db=object(),
        role="operator",
    )

    assert payload.content == "未查询到相关数据。"
    assert payload.evidence_count == 0


async def test_prescription_all_checks_failed_is_explicit_zero_evidence(monkeypatch):
    async def fake_parse(*_args, **_kwargs):
        return {
            "drugs": [{"name": "测试药", "dosage": "测试用量"}],
            "patient_info": {"allergies": []},
        }

    async def fail(*_args, **_kwargs):
        raise RuntimeError("dependency unavailable")

    monkeypatch.setattr(prescription_review, "_parse_prescription", fake_parse)
    monkeypatch.setattr(prescription_review, "_check_interaction", fail)
    monkeypatch.setattr(prescription_review, "_check_allergy", fail)
    monkeypatch.setattr(prescription_review, "_check_duplicate", fail)
    monkeypatch.setattr(prescription_review, "_check_dosage", fail)

    payload = await prescription_review.review_prescription_with_evidence(
        question="审核测试处方",
        llm=FailIfCalledLLM(),
        embedding_model=None,
        vector_store=None,
        neo4j_driver=None,
        role="doctor",
    )

    assert payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert payload.evidence_count == 0


async def test_legacy_prescription_wrapper_blocks_zero_evidence_report(monkeypatch):
    async def zero_evidence_report(**_kwargs):
        return ToolPayload(
            content="模型生成的确定性处方结论",
            evidence_count=0,
        )

    monkeypatch.setattr(
        prescription_review,
        "review_prescription_with_evidence",
        zero_evidence_report,
    )

    report = await prescription_review.review_prescription(
        question="审核处方",
        llm=object(),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        role="doctor",
    )

    assert report == INSUFFICIENT_EVIDENCE_MESSAGE
    assert "确定性处方结论" not in report


async def test_prescription_successful_zero_hit_checks_are_not_evidence(monkeypatch):
    async def fake_parse(*_args, **_kwargs):
        return {
            "drugs": [
                {"name": "测试药A", "dosage": "测试用量A"},
                {"name": "测试药B", "dosage": "测试用量B"},
            ],
            "patient_info": {"allergies": ["无关过敏原"]},
        }

    async def no_hits(*_args, **_kwargs):
        return []

    monkeypatch.setattr(prescription_review, "_parse_prescription", fake_parse)
    monkeypatch.setattr(prescription_review, "search_docs_raw", no_hits)
    monkeypatch.setattr(prescription_review, "search_graph_raw", no_hits)

    payload = await prescription_review.review_prescription_with_evidence(
        question="审核测试处方",
        llm=FailIfCalledLLM(),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        role="doctor",
    )

    assert payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert payload.evidence_count == 0


async def test_prescription_checks_report_actual_hit_and_conflict_counts(monkeypatch):
    async def doc_hits(*_args, **_kwargs):
        return [
            {"doc_name": "说明书A", "page_number": 1, "text": "证据A"},
            {"doc_name": "说明书B", "page_number": 2, "text": "证据B"},
        ]

    async def graph_hits(*_args, **_kwargs):
        return [{"relation": "r1"}, {"relation": "r2"}]

    monkeypatch.setattr(prescription_review, "search_docs_raw", doc_hits)
    monkeypatch.setattr(prescription_review, "search_graph_raw", graph_hits)

    dosage = await prescription_review._check_dosage(
        "测试药", "测试剂量", object(), object(),
    )
    interaction = await prescription_review._check_interaction(
        ["测试药A", "测试药B"], object(), object(),
    )
    allergy = await prescription_review._check_allergy(
        ["测试药"], ["测试药"], object(), object(),
    )
    duplicate = await prescription_review._check_duplicate(
        [{"name": "测试药"}, {"name": "测试药"}],
    )

    assert dosage["evidence_count"] == 2
    assert interaction["evidence_count"] == 2
    assert allergy["evidence_count"] == 1
    assert duplicate["evidence_count"] == 1
