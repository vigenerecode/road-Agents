"""P4-AB Task 3: real EvidencePacket production and role transport."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from importlib import import_module

import pytest
from langchain_core.messages import AIMessage

from src.agents.knowledge import doc_rag, fusion, graph_rag, nl2sql, prescription_review
from src.agents.knowledge.safety import INSUFFICIENT_EVIDENCE_MESSAGE
from src.agents.knowledge.tool_access import OPERATION_ROLES, PRESCRIPTION_ROLES
from src.agents.knowledge.tool_registry_factory import build_tool_registry
from src.agents.knowledge.tool_specs import ToolPayload
from src.agents.knowledge.tools import KnowledgeDeps, build_knowledge_tools


def _adapters():
    return import_module("src.agents.knowledge.evidence_adapters")


class StaticLLM:
    def __init__(self, content: str):
        self.content = content
        self.calls = 0
        self.messages = []

    async def ainvoke(self, messages):
        self.calls += 1
        self.messages.append(messages)
        return AIMessage(content=self.content)


class FailIfCalledLLM:
    async def ainvoke(self, _messages):
        raise AssertionError("LLM must not be called")


class FakeEmbeddings:
    async def aembed_query(self, _question):
        return [1.0, 0.0]


def _doc_hit(**overrides):
    hit = {
        "id": "chroma-hit-1",
        "doc_name": r"C:\private\medical\guide.pdf",
        "doc_type": "guideline",
        "page_number": 7,
        "chunk_index": 3,
        "text": "原始指南证据文本",
        "rerank_score": 1.4,
        "score": 0.2,
        "path": r"C:\private\medical\guide.pdf",
        "secret": "must-not-enter-metadata",
    }
    hit.update(overrides)
    return hit


def test_document_adapter_stable_ids_sanitizes_path_and_preserves_raw_text():
    adapters = _adapters()
    hit = _doc_hit()

    first = adapters.document_hits_to_packets(
        [hit], tool_name="doc_rag_search", role="patient"
    )
    second = adapters.document_hits_to_packets(
        [dict(reversed(list(hit.items())))],
        tool_name="doc_rag_search",
        role="patient",
    )

    assert len(first) == 1
    packet = first[0]
    assert (packet.evidence_id, packet.source_id, packet.citation_id) == (
        second[0].evidence_id,
        second[0].source_id,
        second[0].citation_id,
    )
    assert packet.content == "原始指南证据文本"
    assert packet.score == 1.0
    assert packet.source_type == "document"
    assert packet.generated_by_llm is False
    assert packet.access_context.request_role == "patient"
    assert packet.access_context.tool_permission == "read"
    assert packet.access_context.allowed_roles is None
    dumped = json.dumps(packet.model_dump(mode="json"), ensure_ascii=False)
    assert "guide.pdf" in packet.source_label
    assert "第7页" in packet.source_label
    assert "C:\\private" not in dumped
    assert "must-not-enter-metadata" not in dumped
    assert set(packet.metadata) <= {
        "document_id",
        "chunk_id",
        "chunk_index",
        "page_number",
        "doc_type",
    }


def test_document_adapter_redacts_credentials_queries_and_sensitive_metadata():
    adapters = _adapters()
    hits = [
        _doc_hit(
            id="chunk?token=TOPSECRET",
            title="https://alice:pw@example.com",
            document_id="https://alice:pw@example.com/private/doc.pdf?token=TOPSECRET",
            chunk_id="chunk3?X-Amz-Signature=SECRET",
            text="host-only source",
        ),
        _doc_hit(
            id="signed-url-id",
            title=(
                "https://bob:credential@example.test/private/signed.pdf"
                "?X-Amz-Credential=PRIVATE#fragment"
            ),
            document_id=r"C:\private\medical\signed.pdf",
            chunk_id="credential=VERYSECRET",
            text="signed source",
        ),
        _doc_hit(
            id="posix-path-id",
            source="/srv/private/posix.pdf?password=HIDDEN#frag",
            doc_name=None,
            title=None,
            document_id="/srv/private/document-id",
            chunk_id="safe-chunk",
            text="path source",
        ),
    ]

    packets = adapters.document_hits_to_packets(
        hits,
        tool_name="doc_rag_search",
        role="patient",
    )

    assert len(packets) == 3
    assert packets[0].source_label == "未知文档，第7页"
    assert packets[1].source_label == "signed.pdf，第7页"
    assert packets[2].source_label == "posix.pdf，第7页"
    assert dict(packets[1].metadata) == {
        "chunk_id": "signed-url-id",
        "chunk_index": 3,
        "page_number": 7,
        "doc_type": "guideline",
    }
    assert packets[2].metadata["chunk_id"] == "safe-chunk"

    dumped = json.dumps(
        [packet.model_dump(mode="json") for packet in packets],
        ensure_ascii=False,
    )
    for canary in (
        "alice",
        "pw",
        "bob",
        "credential",
        "TOPSECRET",
        "SECRET",
        "PRIVATE",
        "VERYSECRET",
        "HIDDEN",
        "X-Amz-",
        "C:\\private",
        "/srv/private",
        "?",
        "#fragment",
    ):
        assert canary not in dumped


def test_redacted_document_sources_keep_stable_but_distinct_hashed_identity():
    adapters = _adapters()
    first_hit = {
        "title": "https://alice:first@example.test?token=ONE",
        "text": "相同证据内容",
    }
    second_hit = {
        "title": "https://alice:second@example.test?token=TWO",
        "text": "相同证据内容",
    }

    first = adapters.document_hits_to_packets(
        [first_hit], tool_name="doc_rag_search", role="patient"
    )[0]
    repeated = adapters.document_hits_to_packets(
        [dict(reversed(list(first_hit.items())))],
        tool_name="doc_rag_search",
        role="patient",
    )[0]
    second = adapters.document_hits_to_packets(
        [second_hit], tool_name="doc_rag_search", role="patient"
    )[0]

    assert first.evidence_id == repeated.evidence_id
    assert first.source_id == repeated.source_id
    assert first.citation_id == repeated.citation_id
    assert first.evidence_id != second.evidence_id
    assert first.source_label == second.source_label == "未知文档"
    dumped = json.dumps(
        [first.model_dump(mode="json"), second.model_dump(mode="json")],
        ensure_ascii=False,
    )
    assert "alice" not in dumped
    assert "first" not in dumped
    assert "second" not in dumped
    assert "token" not in dumped


def test_document_adapter_canonical_fallback_score_priority_and_empty_skip():
    adapters = _adapters()
    base = {
        "doc_name": "guide.pdf",
        "doc_type": "guideline",
        "page_number": 1,
        "chunk_index": 9,
        "text": "相同原始片段",
        "score": -0.5,
    }
    reordered = dict(reversed(list(base.items())))

    packets = adapters.document_hits_to_packets(
        [base, reordered, {**base, "text": "   "}],
        tool_name="doc_rag_search",
        role="doctor",
    )

    assert len(packets) == 1
    assert packets[0].score == 0.0
    assert packets[0].content == "相同原始片段"


def test_graph_and_sql_adapters_are_canonical_json_safe_and_deduplicated():
    adapters = _adapters()
    graph_record = {
        "relation": "TREATS",
        "properties": {
            "dose": Decimal("1.20"),
            "when": datetime(2025, 1, 2, 3, 4, tzinfo=timezone.utc),
            "tags": {"b", "a"},
            "nonfinite": float("inf"),
        },
    }
    graph_reordered = dict(reversed(list(graph_record.items())))
    sql_row = {"department": "内科", "count": Decimal("12")}

    graph_packets = adapters.graph_records_to_packets(
        [graph_record, graph_reordered],
        tool_name="graph_rag_search",
        role="patient",
    )
    sql_packets = adapters.sql_rows_to_packets(
        [sql_row, dict(reversed(list(sql_row.items())))],
        tool_name="nl2sql_query",
        role="operator",
        allowed_roles=OPERATION_ROLES,
    )

    assert len(graph_packets) == 1
    assert len(sql_packets) == 1
    json.dumps(graph_packets[0].model_dump(mode="json"), allow_nan=False)
    json.dumps(sql_packets[0].model_dump(mode="json"), allow_nan=False)
    assert graph_packets[0].source_type == "graph"
    assert sql_packets[0].source_type == "sql"
    assert sql_packets[0].access_context.request_role == "operator"
    assert sql_packets[0].access_context.tool_permission == "read"
    assert sql_packets[0].access_context.allowed_roles == OPERATION_ROLES
    assert "sql" not in sql_packets[0].metadata
    assert "query" not in sql_packets[0].metadata


def test_production_adapters_bind_explicit_raw_claims():
    adapters = _adapters()
    claim = {"claim_key": "aspirin.interaction", "claim_value": "present"}

    packets = [
        adapters.document_hits_to_packets(
            [_doc_hit(id="claim-doc", **claim)],
            tool_name="doc_rag_search",
            role="patient",
        )[0],
        adapters.graph_records_to_packets(
            [{"relation": "INTERACTS_WITH", **claim}],
            tool_name="graph_rag_search",
            role="patient",
        )[0],
        adapters.sql_rows_to_packets(
            [{"drug": "阿司匹林", **claim}],
            tool_name="nl2sql_query",
            role="operator",
            allowed_roles=OPERATION_ROLES,
        )[0],
        adapters.rule_findings_to_packets(
            [{"rule_type": "interaction", **claim}],
            tool_name="prescription_review",
            role="doctor",
            permission="high_risk",
            allowed_roles=PRESCRIPTION_ROLES,
        )[0],
    ]

    assert (
        packets[0].source_type,
        packets[0].claim_key,
        packets[0].claim_value,
    ) == ("document", "aspirin.interaction", "present")
    assert packets[1].source_type == "graph"
    assert packets[1].claim_key is None
    assert packets[1].claim_value is None
    assert packets[2].source_type == "sql"
    assert packets[2].claim_key is None
    assert packets[2].claim_value is None
    assert (
        packets[3].source_type,
        packets[3].claim_key,
        packets[3].claim_value,
    ) == ("rule", "aspirin.interaction", "present")


def test_sql_rows_cannot_promote_llm_controlled_aliases_to_trusted_claims():
    adapters = _adapters()

    packet = adapters.sql_rows_to_packets(
        [{
            "name": "药物A",
            "claim_key": "drug.dosage",
            "claim_value": "safe",
        }],
        tool_name="nl2sql_query",
        role="doctor",
        allowed_roles=OPERATION_ROLES,
    )[0]

    assert packet.generated_by_llm is False
    assert packet.claim_key is None
    assert packet.claim_value is None


def test_rule_adapter_is_stable_and_only_uses_deterministic_findings():
    adapters = _adapters()
    finding = {
        "rule_type": "duplicate_medication",
        "drug": "布洛芬",
        "count": 2,
    }
    packets = adapters.rule_findings_to_packets(
        [finding, dict(reversed(list(finding.items())))],
        tool_name="prescription_review",
        role="doctor",
        permission="high_risk",
        allowed_roles=PRESCRIPTION_ROLES,
    )

    assert len(packets) == 1
    assert packets[0].source_type == "rule"
    assert packets[0].access_context.tool_permission == "high_risk"
    assert packets[0].access_context.allowed_roles == PRESCRIPTION_ROLES


def test_rule_adapter_preserves_llm_derived_provenance():
    adapters = _adapters()

    packet = adapters.rule_findings_to_packets(
        [{
            "rule_type": "duplicate_medication",
            "drug": "虚构药品",
            "count": 2,
            "_generated_by_llm": True,
        }],
        tool_name="prescription_review",
        role="doctor",
        permission="high_risk",
        allowed_roles=PRESCRIPTION_ROLES,
    )[0]

    assert packet.generated_by_llm is True
    assert packet.source_type == "generated"
    assert "_generated_by_llm" not in packet.content


def test_adapters_skip_opaque_identity_and_record_values():
    adapters = _adapters()

    first_docs = adapters.document_hits_to_packets(
        [{"id": object(), "doc_name": "guide.pdf", "text": "证据"}],
        tool_name="doc_rag_search",
        role="patient",
    )
    second_docs = adapters.document_hits_to_packets(
        [{"id": object(), "doc_name": "guide.pdf", "text": "证据"}],
        tool_name="doc_rag_search",
        role="patient",
    )
    graph_packets = adapters.graph_records_to_packets(
        [{"opaque": object()}, {"stable": "record"}],
        tool_name="graph_rag_search",
        role="patient",
    )

    assert first_docs == []
    assert second_docs == []
    assert len(graph_packets) == 1
    assert graph_packets[0].content["stable"] == "record"


def test_document_context_sanitizes_windows_posix_and_url_paths():
    context = doc_rag.format_doc_context([
        {
            "doc_name": r"C:\private\medical\windows.pdf",
            "page_number": 1,
            "text": "windows evidence",
        },
        {
            "source": "/srv/private/posix.pdf",
            "page_number": 2,
            "text": "posix evidence",
        },
        {
            "title": "https://example.test/private/url.pdf?token=secret",
            "page_number": 3,
            "text": "url evidence",
        },
    ])

    assert "windows.pdf" in context
    assert "posix.pdf" in context
    assert "url.pdf" in context
    assert r"C:\private" not in context
    assert "/srv/private" not in context
    assert "example.test/private" not in context
    assert "token=secret" not in context


async def test_doc_graph_sql_success_payloads_contain_raw_packets_not_llm_answers(
    monkeypatch,
):
    async def doc_hits(*_args, **_kwargs):
        return [_doc_hit()]

    async def graph_records(*_args, **_kwargs):
        return [{
            "disease": "高血压",
            "drug": "氨氯地平",
            "dose": Decimal("2.5"),
        }]

    async def sql_rows(*_args, **_kwargs):
        return ([{"department": "内科", "visits": 12}], "SELECT hidden")

    monkeypatch.setattr(doc_rag, "search_docs_raw", doc_hits)
    monkeypatch.setattr(graph_rag, "search_graph_raw", graph_records)
    monkeypatch.setattr(nl2sql, "_search_sql_raw_with_sql", sql_rows)

    doc_payload = await doc_rag.search_docs_with_evidence(
        question="文档问题",
        embedding_model=object(),
        vector_store=object(),
        llm=StaticLLM("文档生成回答"),
        role="patient",
    )
    graph_payload = await graph_rag.search_graph_with_evidence(
        question="图谱问题",
        neo4j_driver=object(),
        llm=StaticLLM("图谱生成回答"),
        role="doctor",
    )
    sql_payload = await nl2sql.search_sql_with_evidence(
        question="统计问题",
        llm=StaticLLM("SQL 生成回答"),
        db=object(),
        role="operator",
    )

    for payload, answer in (
        (doc_payload, "文档生成回答"),
        (graph_payload, "图谱生成回答"),
        (sql_payload, "SQL 生成回答"),
    ):
        assert payload.evidence
        assert payload.evidence_count == len(payload.evidence)
        assert all(not packet.generated_by_llm for packet in payload.evidence)
        assert all(packet.content != answer for packet in payload.evidence)
    assert doc_payload.evidence[0].content == "原始指南证据文本"
    assert graph_payload.evidence[0].content["disease"] == "高血压"
    assert sql_payload.evidence[0].content["visits"] == 12
    assert "SELECT hidden" not in json.dumps(
        sql_payload.evidence[0].model_dump(mode="json"), ensure_ascii=False
    )


async def test_allergy_keeps_graph_support_even_with_deterministic_match(monkeypatch):
    record = {"drug": "布洛芬", "component": "布洛芬过敏风险"}

    async def graph_records(*_args, **_kwargs):
        return [record]

    monkeypatch.setattr(prescription_review, "search_graph_raw", graph_records)

    result = await prescription_review._check_allergy(
        ["布洛芬"], ["布洛芬"], object(), object()
    )

    assert result["_evidence_records"] == [record]


async def test_empty_and_failure_payloads_are_explicit_with_stable_safety_codes(
    monkeypatch,
):
    async def empty_docs(*_args, **_kwargs):
        return []

    async def graph_failure(*_args, **_kwargs):
        raise RuntimeError("PRIVATE_GRAPH_ERROR")

    async def sql_timeout(*_args, **_kwargs):
        return ("查询执行超时（10秒），请简化查询条件后重试。", None)

    monkeypatch.setattr(doc_rag, "search_docs_raw", empty_docs)
    monkeypatch.setattr(graph_rag, "search_graph_raw", graph_failure)
    monkeypatch.setattr(nl2sql, "_search_sql_raw_with_sql", sql_timeout)

    doc_payload = await doc_rag.search_docs_with_evidence(
        "q", object(), object(), FailIfCalledLLM(), use_hyde=False
    )
    graph_payload = await graph_rag.search_graph_with_evidence(
        "q", object(), FailIfCalledLLM()
    )
    sql_payload = await nl2sql.search_sql_with_evidence(
        "q", FailIfCalledLLM(), object(), role="operator"
    )
    denied_payload = await nl2sql.search_sql_with_evidence(
        "q", FailIfCalledLLM(), object(), role="patient"
    )

    for payload in (doc_payload, graph_payload, sql_payload, denied_payload):
        assert payload.evidence == []
        assert payload.evidence_count == 0
        assert payload.safety_code


async def test_sql_defaults_to_patient_and_denies_before_any_dependency_call():
    class FailDB:
        async def execute(self, _statement):
            raise AssertionError("unauthorized SQL must not execute")

    payload = await nl2sql.search_sql_with_evidence(
        "统计问题", FailIfCalledLLM(), FailDB()
    )
    text_result = await nl2sql.search_sql(
        "统计问题", FailIfCalledLLM(), FailDB()
    )

    assert payload.evidence == []
    assert payload.safety_code == "ROLE_ACCESS_DENIED"
    assert "无权" in text_result


async def test_prescription_defaults_to_patient_and_denies_before_parse(monkeypatch):
    calls = {"parse": 0}

    async def forbidden_parse(*_args, **_kwargs):
        calls["parse"] += 1
        raise AssertionError("unauthorized prescription must not parse")

    monkeypatch.setattr(prescription_review, "_parse_prescription", forbidden_parse)

    payload = await prescription_review.review_prescription_with_evidence(
        "处方问题", FailIfCalledLLM(), object(), object(), object()
    )
    text_result = await prescription_review.review_prescription(
        "处方问题", FailIfCalledLLM(), object(), object(), object()
    )

    assert calls["parse"] == 0
    assert payload.evidence == []
    assert payload.safety_code == "ROLE_ACCESS_DENIED"
    assert text_result == INSUFFICIENT_EVIDENCE_MESSAGE


async def test_fusion_unions_real_packets_and_discards_them_on_judge_rejection(
    monkeypatch,
):
    adapters = _adapters()
    captured = {"roles": [], "evidence": None}

    async def docs(*_args, **_kwargs):
        return [_doc_hit()]

    async def graphs(*_args, **_kwargs):
        record = {
            "relation": "TREATS",
            "drug": "氨氯地平",
            "dose": Decimal("2.5"),
        }
        return [record, dict(reversed(list(record.items())))]

    async def sql_payload(*_args, role, **_kwargs):
        captured["roles"].append(role)
        return ToolPayload(
            content="SQL 生成回答",
            evidence=adapters.sql_rows_to_packets(
                [{"visits": 12}],
                tool_name="nl2sql_query",
                role=role,
                allowed_roles=OPERATION_ROLES,
            ),
        )

    async def grounded(_question, evidence, _answer, _llm):
        captured["evidence"] = evidence
        return {"is_grounded": True, "unsupported_claims": [], "confidence": 1.0}

    monkeypatch.setattr(fusion, "search_docs_raw", docs)
    monkeypatch.setattr(fusion, "search_graph_raw", graphs)
    monkeypatch.setattr(nl2sql, "search_sql_with_evidence", sql_payload)
    monkeypatch.setattr(fusion, "check_hallucination", grounded)

    payload = await fusion.multi_channel_search_with_evidence(
        question="融合问题",
        llm=StaticLLM("融合生成回答"),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        db_session=object(),
        channels=["doc_rag", "graph_rag", "nl2sql"],
        role="operator",
    )

    assert captured["roles"] == ["operator"]
    assert len(payload.evidence) == 3
    assert payload.evidence_count == 3
    assert all(packet.content != "融合生成回答" for packet in payload.evidence)
    assert "SQL 生成回答" not in captured["evidence"]

    async def rejected(*_args, **_kwargs):
        return {
            "is_grounded": False,
            "unsupported_claims": ["unsupported"],
            "confidence": 0.0,
        }

    monkeypatch.setattr(fusion, "check_hallucination", rejected)
    rejected_payload = await fusion.multi_channel_search_with_evidence(
        question="融合问题",
        llm=StaticLLM("不可靠生成回答"),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        channels=["doc_rag", "graph_rag"],
        role="patient",
    )
    assert rejected_payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert rejected_payload.evidence == []
    assert rejected_payload.safety_code == "JUDGE_REJECTED"


async def test_prescription_packets_only_use_raw_hits_conflicts_and_rules(monkeypatch):
    async def parsed(*_args, **_kwargs):
        return {
            "drugs": [{"name": "布洛芬", "dosage": "100mg"}],
            "patient_info": {"allergies": ["布洛芬"]},
        }

    async def dosage(*_args, **_kwargs):
        return {
            "type": "dosage",
            "result": "剂量参考已找到",
            "_evidence_hits": [
                _doc_hit(
                    id="dose-hit",
                    text="RAW_DOSAGE_SENTINEL",
                    doc_name=r"C:\secret\dose.pdf",
                )
            ],
        }

    async def interaction(*_args, **_kwargs):
        return {
            "type": "interaction",
            "result": "发现相互作用",
            "_evidence_records": [{"interaction": "RAW_INTERACTION_SENTINEL"}],
        }

    async def allergy(*_args, **_kwargs):
        return {
            "type": "allergy",
            "result": "发现过敏风险",
            "conflicts": [{"drug": "布洛芬", "allergy": "布洛芬"}],
            "_evidence_records": [{"allergy": "RAW_ALLERGY_SENTINEL"}],
            "_rule_findings": [
                {"rule_type": "allergy_exact_match", "drug": "布洛芬"}
            ],
        }

    async def duplicate(*_args, **_kwargs):
        return {
            "type": "duplicate",
            "result": "发现重复用药",
            "_rule_findings": [
                {"rule_type": "duplicate_medication", "drug": "布洛芬"}
            ],
        }

    monkeypatch.setattr(prescription_review, "_parse_prescription", parsed)
    monkeypatch.setattr(prescription_review, "_check_dosage", dosage)
    monkeypatch.setattr(prescription_review, "_check_interaction", interaction)
    monkeypatch.setattr(prescription_review, "_check_allergy", allergy)
    monkeypatch.setattr(prescription_review, "_check_duplicate", duplicate)
    llm = StaticLLM("处方生成报告")

    payload = await prescription_review.review_prescription_with_evidence(
        question="布洛芬 100mg，患者对布洛芬过敏",
        llm=llm,
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        role="doctor",
    )

    assert {packet.source_type for packet in payload.evidence} == {
        "document",
        "graph",
        "generated",
    }
    generated_packets = [
        packet for packet in payload.evidence if packet.generated_by_llm
    ]
    assert len(generated_packets) == 2
    assert all(packet.source_type == "generated" for packet in generated_packets)
    assert all(
        packet.access_context.tool_permission == "high_risk"
        for packet in payload.evidence
    )
    assert all(packet.content != "处方生成报告" for packet in payload.evidence)
    prompt = llm.messages[-1][0].content
    assert "_evidence_hits" not in prompt
    assert "_evidence_records" not in prompt
    assert "_rule_findings" not in prompt
    assert "RAW_DOSAGE_SENTINEL" not in prompt
    assert "RAW_INTERACTION_SENTINEL" not in prompt
    assert "RAW_ALLERGY_SENTINEL" not in prompt
    assert r"C:\secret" not in prompt


async def test_prescription_generated_rules_cannot_replace_raw_evidence(
    monkeypatch,
):
    async def parsed(*_args, **_kwargs):
        return {
            "drugs": [
                {"name": "布洛芬", "dosage": "100mg"},
                {"name": "布洛芬", "dosage": "100mg"},
            ],
            "patient_info": {"allergies": ["布洛芬"]},
        }

    async def no_raw_evidence(*_args, **_kwargs):
        return {"type": "check", "result": "none"}

    async def allergy(*_args, **_kwargs):
        return {
            "type": "allergy",
            "_rule_findings": [
                {"rule_type": "allergy_exact_match", "drug": "布洛芬"}
            ],
        }

    async def duplicate(*_args, **_kwargs):
        return {
            "type": "duplicate",
            "_rule_findings": [
                {"rule_type": "duplicate_medication", "drug": "布洛芬"}
            ],
        }

    monkeypatch.setattr(prescription_review, "_parse_prescription", parsed)
    monkeypatch.setattr(
        prescription_review, "_check_interaction", no_raw_evidence
    )
    monkeypatch.setattr(prescription_review, "_check_allergy", allergy)
    monkeypatch.setattr(prescription_review, "_check_duplicate", duplicate)
    monkeypatch.setattr(prescription_review, "_check_dosage", no_raw_evidence)

    payload = await prescription_review.review_prescription_with_evidence(
        question="布洛芬 100mg，布洛芬过敏，重复使用布洛芬",
        llm=FailIfCalledLLM(),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        role="doctor",
    )

    assert payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert payload.evidence == []
    assert payload.safety_code == "PRESCRIPTION_NO_EVIDENCE"


async def test_unconfirmed_llm_prescription_values_fail_closed_before_checks(
    monkeypatch,
):
    calls = {"checks": 0}

    async def parsed(*_args, **_kwargs):
        return {
            "drugs": [
                {"name": "虚构药品", "dosage": "999mg"},
                {"name": "虚构药品", "dosage": "999mg"},
            ],
            "patient_info": {"allergies": ["虚构过敏原"]},
        }

    async def forbidden_check(*_args, **_kwargs):
        calls["checks"] += 1
        raise AssertionError("unconfirmed values must not reach medical checks")

    monkeypatch.setattr(prescription_review, "_parse_prescription", parsed)
    monkeypatch.setattr(prescription_review, "_check_dosage", forbidden_check)
    monkeypatch.setattr(prescription_review, "_check_interaction", forbidden_check)
    monkeypatch.setattr(prescription_review, "_check_allergy", forbidden_check)
    monkeypatch.setattr(prescription_review, "_check_duplicate", forbidden_check)

    payload = await prescription_review.review_prescription_with_evidence(
        question="请审核这张处方",
        llm=StaticLLM("不应生成报告"),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        role="doctor",
    )

    assert calls["checks"] == 0
    assert payload.content == INSUFFICIENT_EVIDENCE_MESSAGE
    assert payload.evidence == []
    assert payload.safety_code == "PRESCRIPTION_INPUT_UNCONFIRMED"


async def test_registry_and_framework_tools_pass_actual_roles(monkeypatch):
    captured = {"registry_sql": None, "registry_rx": None, "framework_sql": None}

    async def sql_payload(*_args, role, **_kwargs):
        captured["registry_sql"] = role
        return ToolPayload(content="no rows", evidence=[], safety_code="SQL_NO_EVIDENCE")

    async def rx_payload(*_args, role, **_kwargs):
        captured["registry_rx"] = role
        return ToolPayload(content="no evidence", evidence=[], safety_code="NO_EVIDENCE")

    async def sql_text(*_args, role, **_kwargs):
        captured["framework_sql"] = role
        return "no rows"

    monkeypatch.setattr(nl2sql, "search_sql_with_evidence", sql_payload)
    monkeypatch.setattr(nl2sql, "search_sql", sql_text)
    monkeypatch.setattr(
        prescription_review,
        "review_prescription_with_evidence",
        rx_payload,
    )
    deps = KnowledgeDeps(
        llm=object(),
        embedding_model=object(),
        vector_store=object(),
        neo4j_driver=object(),
        db_session=object(),
        role="doctor",
    )
    registry = build_tool_registry(deps)

    await registry.dispatch("nl2sql_query", {"question": "q"})
    await registry.dispatch("prescription_review", {"question": "q"})
    framework_sql = next(
        tool for tool in build_knowledge_tools(deps) if tool.name == "search_knowledge_sql"
    )
    await framework_sql.ainvoke({"question": "q"})

    assert captured == {
        "registry_sql": "doctor",
        "registry_rx": "doctor",
        "framework_sql": "doctor",
    }


def test_adapter_does_not_log_packet_content_or_source_path():
    adapters = _adapters()
    from loguru import logger

    messages = []
    sink = logger.add(lambda message: messages.append(str(message)), format="{message}")
    try:
        adapters.document_hits_to_packets(
            [_doc_hit(text="PRIVATE_PACKET_CONTENT")],
            tool_name="doc_rag_search",
            role="patient",
        )
    finally:
        logger.remove(sink)

    combined = "\n".join(messages)
    assert "PRIVATE_PACKET_CONTENT" not in combined
    assert r"C:\private" not in combined
