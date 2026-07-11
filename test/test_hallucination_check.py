import pytest
from langchain_core.messages import AIMessage

from src.agents.knowledge import fusion, nl2sql
from src.agents.knowledge.hallucination_check import check_hallucination
from src.agents.knowledge.react_runner import INSUFFICIENT_EVIDENCE_MESSAGE
from src.agents.knowledge.tool_specs import ToolPayload


class RaisingLLM:
    async def ainvoke(self, _messages):
        raise RuntimeError("P05_HALLUCINATION_CANARY")


class InvalidJsonLLM:
    async def ainvoke(self, _messages):
        return AIMessage(content="not-json")


class StaticJsonLLM:
    def __init__(self, content: str):
        self.content = content

    async def ainvoke(self, _messages):
        return AIMessage(content=self.content)


async def test_checker_exception_is_not_reported_as_grounded():
    result = await check_hallucination(
        question="q",
        evidence="e",
        answer="a",
        llm=RaisingLLM(),
    )

    assert result == {
        "is_grounded": False,
        "unsupported_claims": [],
        "confidence": 0.0,
        "error_code": "HALLUCINATION_CHECK_FAILED",
    }


async def test_checker_invalid_json_is_not_reported_as_grounded():
    result = await check_hallucination(
        question="q",
        evidence="e",
        answer="a",
        llm=InvalidJsonLLM(),
    )

    assert result["is_grounded"] is False
    assert result["confidence"] == 0.0
    assert result["error_code"] == "HALLUCINATION_CHECK_FAILED"


@pytest.mark.parametrize(
    "judge_json",
    [
        '{"is_grounded": "false", "unsupported_claims": [], "confidence": 0.9}',
        '{"is_grounded": true, "unsupported_claims": [], "confidence": "0.9"}',
        '{"is_grounded": true, "unsupported_claims": [], "confidence": true}',
        '{"is_grounded": true, "unsupported_claims": [], "confidence": Infinity}',
        '{"is_grounded": true, "unsupported_claims": [], "confidence": 1e309}',
        '{"is_grounded": true, "unsupported_claims": [], "confidence": -0.1}',
        '{"is_grounded": true, "unsupported_claims": [], "confidence": 1.1}',
        '{"is_grounded": true, "confidence": 0.9}',
        '{"is_grounded": true, "unsupported_claims": "none", "confidence": 0.9}',
        '{"is_grounded": true, "unsupported_claims": {}, "confidence": 0.9}',
        '{"is_grounded": true, "unsupported_claims": [1], "confidence": 0.9}',
        '{"is_grounded": true, "unsupported_claims": ["claim", null], "confidence": 0.9}',
    ],
)
async def test_checker_rejects_invalid_judge_field_types_and_ranges(judge_json):
    result = await check_hallucination(
        question="q",
        evidence="e",
        answer="a",
        llm=StaticJsonLLM(judge_json),
    )

    assert result == {
        "is_grounded": False,
        "unsupported_claims": [],
        "confidence": 0.0,
        "error_code": "HALLUCINATION_CHECK_FAILED",
    }


async def test_checker_nonempty_unsupported_claims_force_ungrounded():
    result = await check_hallucination(
        question="q",
        evidence="e",
        answer="a",
        llm=StaticJsonLLM(
            '{"is_grounded": true, "unsupported_claims": ["无依据剂量"], '
            '"confidence": 1.0}'
        ),
    )

    assert result == {
        "is_grounded": False,
        "unsupported_claims": ["无依据剂量"],
        "confidence": 1.0,
    }


class UnsafeDraftLLM:
    async def ainvoke(self, _messages):
        return AIMessage(content="未经证据支持的明确剂量：每天服用 999mg。")


class FakeEmbeddings:
    async def aembed_query(self, _question):
        return [1.0, 0.0]


class FusionAnswerLLM:
    async def ainvoke(self, _messages):
        return AIMessage(content="基于 SQL 证据的融合回答")


async def _grounded(*_args, **_kwargs):
    return {
        "is_grounded": True,
        "unsupported_claims": [],
        "confidence": 1.0,
    }


async def test_fusion_ungrounded_draft_is_blocked(monkeypatch):
    async def fake_docs(*_args, **_kwargs):
        return [{
            "id": "doc-1",
            "doc_name": "guide",
            "page_number": 1,
            "text": "仅为测试证据",
        }]

    async def fake_graph(*_args, **_kwargs):
        return []

    async def fake_check(*_args, **_kwargs):
        return {
            "is_grounded": False,
            "unsupported_claims": ["明确剂量"],
            "confidence": 0.0,
            "error_code": "HALLUCINATION_CHECK_FAILED",
        }

    monkeypatch.setattr(fusion, "search_docs_raw", fake_docs)
    monkeypatch.setattr(fusion, "search_graph_raw", fake_graph)
    monkeypatch.setattr(fusion, "check_hallucination", fake_check)

    payload = await fusion.multi_channel_search_with_evidence(
        question="怎么用药",
        llm=UnsafeDraftLLM(),
        embedding_model=FakeEmbeddings(),
        vector_store=object(),
        neo4j_driver=object(),
    )

    assert payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert payload.evidence_count == 0
    assert "999mg" not in payload.content


async def test_fusion_default_ungrounded_code_is_canonical_judge_rejected(
    monkeypatch,
):
    async def fake_docs(*_args, **_kwargs):
        return [{
            "id": "doc-1",
            "doc_name": "guide",
            "page_number": 1,
            "text": "仅为测试证据",
        }]

    async def fake_graph(*_args, **_kwargs):
        return []

    async def fake_check(*_args, **_kwargs):
        return {
            "is_grounded": False,
            "unsupported_claims": ["unsupported"],
            "confidence": 0.0,
            "error_code": "UNTRUSTED_JUDGE_DETAIL",
        }

    monkeypatch.setattr(fusion, "search_docs_raw", fake_docs)
    monkeypatch.setattr(fusion, "search_graph_raw", fake_graph)
    monkeypatch.setattr(fusion, "check_hallucination", fake_check)

    payload = await fusion.multi_channel_search_with_evidence(
        question="怎么用药",
        llm=UnsafeDraftLLM(),
        embedding_model=FakeEmbeddings(),
        vector_store=object(),
        neo4j_driver=object(),
    )

    assert payload.evidence == []
    assert payload.safety_code == "JUDGE_REJECTED"


async def test_fusion_all_failed_is_explicit_zero_evidence(monkeypatch):
    async def fail(*_args, **_kwargs):
        raise RuntimeError("dependency unavailable")

    monkeypatch.setattr(fusion, "search_docs_raw", fail)
    monkeypatch.setattr(fusion, "search_graph_raw", fail)

    payload = await fusion.multi_channel_search_with_evidence(
        question="问题",
        llm=UnsafeDraftLLM(),
        embedding_model=FakeEmbeddings(),
        vector_store=object(),
        neo4j_driver=object(),
    )

    assert payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert payload.evidence_count == 0


async def test_fusion_nl2sql_zero_evidence_is_not_added_as_a_source(monkeypatch):
    calls = {"with_evidence": 0}

    async def legacy_sql(*_args, **_kwargs):
        return "未查询到相关数据。"

    async def sql_with_evidence(*_args, **_kwargs):
        calls["with_evidence"] += 1
        return ToolPayload(content="未查询到相关数据。", evidence_count=0)

    monkeypatch.setattr(nl2sql, "search_sql", legacy_sql)
    monkeypatch.setattr(nl2sql, "search_sql_with_evidence", sql_with_evidence)
    monkeypatch.setattr(fusion, "check_hallucination", _grounded)

    payload = await fusion.multi_channel_search_with_evidence(
        question="统计问题",
        llm=FusionAnswerLLM(),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        db_session=object(),
        channels=["nl2sql"],
        role="operator",
    )

    assert calls["with_evidence"] == 1
    assert payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert payload.evidence_count == 0


async def test_fusion_nl2sql_rejects_legacy_counts_only_payload(monkeypatch):
    calls = {"with_evidence": 0}

    async def legacy_sql(*_args, **_kwargs):
        return "legacy answer"

    async def sql_with_evidence(*_args, **_kwargs):
        calls["with_evidence"] += 1
        return ToolPayload(content="三行 SQL 证据", evidence_count=3)

    monkeypatch.setattr(nl2sql, "search_sql", legacy_sql)
    monkeypatch.setattr(nl2sql, "search_sql_with_evidence", sql_with_evidence)
    monkeypatch.setattr(fusion, "check_hallucination", _grounded)

    payload = await fusion.multi_channel_search_with_evidence(
        question="统计问题",
        llm=FusionAnswerLLM(),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        db_session=object(),
        channels=["nl2sql"],
        role="operator",
    )

    assert calls["with_evidence"] == 1
    assert payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert payload.evidence == []
    assert payload.evidence_count == 0
    assert payload.safety_code == "FUSION_NO_EVIDENCE"


async def test_patient_fusion_nl2sql_request_fails_closed_before_sql(monkeypatch):
    calls = {"with_evidence": 0}

    async def forbidden_sql(*_args, **_kwargs):
        calls["with_evidence"] += 1
        raise AssertionError("patient role must not schedule nl2sql")

    monkeypatch.setattr(nl2sql, "search_sql_with_evidence", forbidden_sql)

    payload = await fusion.multi_channel_search_with_evidence(
        question="统计问题",
        llm=RaisingLLM(),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        db_session=object(),
        channels=["nl2sql"],
        role="patient",
    )

    assert calls["with_evidence"] == 0
    assert payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert payload.evidence == []
    assert payload.evidence_count == 0
    assert payload.safety_code == "ROLE_ACCESS_DENIED"
