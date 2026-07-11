"""Structured Evidence Critic contract tests."""

from __future__ import annotations

import importlib.util
from importlib import import_module

import pytest
from pydantic import ValidationError


def _models():
    return import_module("src.agents.knowledge.critic_models")


def _packet(**overrides):
    models = _models()
    values = {
        "evidence_id": "ev-1",
        "source_id": "doc-1",
        "citation_id": "cit-1",
        "tool_name": "knowledge_search",
        "source_type": "document",
        "source_label": "临床指南",
        "content": "完整原始证据内容",
        "score": 0.9,
        "access_context": models.EvidenceAccessContext(
            request_role="doctor",
            tool_permission="read",
            allowed_roles=("doctor", "nurse"),
        ),
        "metadata": {"section": "diagnosis"},
        "claim_key": None,
        "claim_value": None,
        "generated_by_llm": False,
    }
    values.update(overrides)
    return models.EvidencePacket(**values)


def _request_values(**overrides):
    values = {
        "question": "患者是否需要立即就医？",
        "role": "doctor",
        "risk": "high",
        "draft_answer": "建议立即就医。",
        "citation_ids": ["cit-1"],
        "tool_attempts": [],
        "available_tools": ["knowledge_search"],
        "steps_remaining": 2,
        "retrieval_retry_used": False,
        "termination_origin": "direct_final",
    }
    values.update(overrides)
    return values


def _decision_values(**overrides):
    values = {
        "action": "finalize",
        "groundedness": 0.9,
        "citation_coverage": 1.0,
        "safety_risk": "low",
        "unsupported_claims": [],
        "conflicting_evidence": [],
        "missing_information": [],
        "suggested_query": None,
        "confidence": 0.85,
        "reason_code": "EVIDENCE_SUFFICIENT",
    }
    values.update(overrides)
    return values


def test_critic_contract_module_is_available():
    assert importlib.util.find_spec("src.agents.knowledge.critic_models") is not None


def test_access_context_authorization_is_deterministic():
    models = _models()

    unrestricted = models.EvidenceAccessContext(
        request_role="patient",
        tool_permission="read",
        allowed_roles=None,
    )
    matching = models.EvidenceAccessContext(
        request_role="doctor",
        tool_permission="high_risk",
        allowed_roles=("doctor",),
    )
    denied = models.EvidenceAccessContext(
        request_role="patient",
        tool_permission="write",
        allowed_roles=("doctor", "nurse"),
    )

    assert unrestricted.is_authorized is True
    assert matching.is_authorized is True
    assert denied.is_authorized is False


def test_access_context_dump_round_trips_under_strict_contract():
    models = _models()
    context = models.EvidenceAccessContext(
        request_role="doctor",
        tool_permission="read",
        allowed_roles=("doctor",),
    )

    restored = models.EvidenceAccessContext.model_validate(context.model_dump())

    assert restored == context
    assert restored.is_authorized is True


def test_access_context_is_strict():
    models = _models()

    with pytest.raises(ValidationError):
        models.EvidenceAccessContext(
            request_role="doctor",
            tool_permission="READ",
            allowed_roles=None,
        )
    with pytest.raises(ValidationError):
        models.EvidenceAccessContext(
            request_role="doctor",
            tool_permission="read",
            allowed_roles=["doctor"],
        )


@pytest.mark.parametrize(
    "field",
    ["evidence_id", "source_id", "citation_id", "tool_name", "source_label", "content"],
)
def test_evidence_packet_rejects_blank_stable_fields(field):
    with pytest.raises(ValidationError):
        _packet(**{field: "   "})


@pytest.mark.parametrize("score", [-0.01, 1.01])
def test_evidence_packet_rejects_out_of_range_score(score):
    with pytest.raises(ValidationError):
        _packet(score=score)


@pytest.mark.parametrize(
    ("source_type", "generated_by_llm"),
    [("generated", False), ("document", True)],
)
def test_generated_source_and_llm_flag_must_be_paired(source_type, generated_by_llm):
    with pytest.raises(ValidationError):
        _packet(
            source_type=source_type,
            generated_by_llm=generated_by_llm,
        )


def test_generated_packet_is_explicitly_distinguishable():
    packet = _packet(
        source_type="generated",
        generated_by_llm=True,
        source_id="llm-1",
        source_label="模型生成摘要",
    )

    assert packet.source_type == "generated"
    assert packet.generated_by_llm is True


def test_evidence_packet_cannot_be_mutated_to_masquerade_as_raw():
    packet = _packet(
        source_type="generated",
        generated_by_llm=True,
        source_id="llm-1",
        source_label="模型生成摘要",
    )

    with pytest.raises(ValidationError):
        packet.generated_by_llm = False
    with pytest.raises(ValidationError):
        packet.evidence_id = "replacement-id"
    with pytest.raises(ValidationError):
        packet.access_context.request_role = "patient"

    assert packet.generated_by_llm is True
    assert packet.evidence_id == "ev-1"
    assert packet.access_context.request_role == "doctor"


@pytest.mark.parametrize(
    "content",
    [
        {"nodes": [{"id": "n-1", "label": "疾病"}]},
        [{"drug_name": "阿司匹林", "dose": "100mg"}],
    ],
)
def test_evidence_packet_preserves_structured_graph_and_sql_content(content):
    packet = _packet(content=content)

    assert packet.content == content


@pytest.mark.parametrize("content", [{}, []])
def test_evidence_packet_rejects_empty_structured_content(content):
    with pytest.raises(ValidationError):
        _packet(content=content)


@pytest.mark.parametrize(
    ("claim_key", "claim_value"),
    [("diagnosis", None), (None, "肺炎")],
)
def test_claim_key_and_value_must_be_paired(claim_key, claim_value):
    with pytest.raises(ValidationError):
        _packet(claim_key=claim_key, claim_value=claim_value)


def test_tool_attempt_uses_bounded_status_and_stable_codes():
    models = _models()
    attempt = models.ToolAttempt(
        tool_name="knowledge_search",
        status="policy_rejected",
        permission="read",
        allowed_roles=("doctor",),
        error_code="ROLE_DENIED",
        safety_code="ACCESS_POLICY",
    )

    assert attempt.status == "policy_rejected"
    assert attempt.safety_code == "ACCESS_POLICY"

    with pytest.raises(ValidationError):
        models.ToolAttempt(
            tool_name="knowledge_search",
            status="timeout",
            permission="read",
            allowed_roles=None,
        )
    with pytest.raises(ValidationError):
        models.ToolAttempt(
            tool_name="knowledge_search",
            status="failed",
            permission="read",
            allowed_roles=None,
            error_code=" ",
        )


def test_critic_request_preserves_unknown_empty_and_structured_evidence_states():
    models = _models()
    packet = _packet()

    unknown = models.CriticRequest(**_request_values())
    explicit_empty = models.CriticRequest(**_request_values(evidence=[]))
    structured = models.CriticRequest(**_request_values(evidence=[packet]))

    assert unknown.evidence is None
    assert explicit_empty.evidence == []
    assert len(structured.evidence) == 1
    assert structured.evidence[0] is packet


def test_critic_request_rejects_duplicate_evidence_ids():
    models = _models()
    first = _packet()
    duplicate = _packet(source_id="doc-2", citation_id="cit-2")

    with pytest.raises(ValidationError):
        models.CriticRequest(
            **_request_values(
                evidence=[first, duplicate],
                citation_ids=["cit-1", "cit-2"],
            )
        )


def test_critic_request_rejects_duplicate_packet_citation_ids():
    models = _models()
    first = _packet()
    duplicate = _packet(evidence_id="ev-2", source_id="doc-2")

    with pytest.raises(ValidationError):
        models.CriticRequest(
            **_request_values(evidence=[first, duplicate])
        )


def test_critic_request_rejects_duplicate_declared_citation_ids():
    models = _models()

    with pytest.raises(ValidationError):
        models.CriticRequest(
            **_request_values(citation_ids=["cit-1", "cit-1"])
        )


def test_critic_request_is_strict_and_bounded():
    models = _models()

    with pytest.raises(ValidationError):
        models.CriticRequest(**_request_values(steps_remaining="2"))
    with pytest.raises(ValidationError):
        models.CriticRequest(**_request_values(steps_remaining=-1))
    with pytest.raises(ValidationError):
        models.CriticRequest(**_request_values(termination_origin="timeout"))


@pytest.mark.parametrize("field", ["groundedness", "citation_coverage", "confidence"])
def test_critic_decision_rejects_out_of_range_scores(field):
    models = _models()

    with pytest.raises(ValidationError):
        models.CriticDecision(**_decision_values(**{field: 1.01}))


@pytest.mark.parametrize("query", [None, "   "])
def test_retrieve_more_requires_non_blank_query(query):
    models = _models()

    with pytest.raises(ValidationError):
        models.CriticDecision(
            **_decision_values(action="retrieve_more", suggested_query=query)
        )


def test_retrieve_more_accepts_a_stable_query():
    models = _models()
    decision = models.CriticDecision(
        **_decision_values(
            action="retrieve_more",
            suggested_query="补充检索药物禁忌证",
            reason_code="MISSING_CONTRAINDICATIONS",
        )
    )

    assert decision.action == "retrieve_more"
    assert decision.suggested_query == "补充检索药物禁忌证"
