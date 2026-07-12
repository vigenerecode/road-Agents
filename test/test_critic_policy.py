from __future__ import annotations

import pytest

from src.agents.knowledge.critic_models import (
    ClaimCitation,
    CriticDecision,
    CriticRequest,
    EvidenceAccessContext,
    EvidencePacket,
    ToolAttempt,
)
from src.agents.knowledge.critic_policy import (
    apply_model_critic,
    classify_risk,
    render_claim_bound_answer,
    review_critic_request,
    should_call_model_critic,
)
from src.agents.knowledge.evidence_adapters import document_hits_to_packets


def _packet(
    *,
    citation_id: str = "cit-doc-1",
    evidence_id: str = "ev-doc-1",
    role: str = "patient",
    allowed_roles: tuple[str, ...] | None = None,
    generated: bool = False,
    claim_key: str | None = "medical.fact",
    claim_value: str | None = "supported",
) -> EvidencePacket:
    return EvidencePacket(
        evidence_id=evidence_id,
        source_id=f"src-{evidence_id}",
        citation_id=citation_id,
        tool_name="doc_rag_search",
        source_type="generated" if generated else "document",
        source_label="测试来源",
        content="生成摘要" if generated else "原始证据",
        access_context=EvidenceAccessContext(
            request_role=role,
            tool_permission="read",
            allowed_roles=allowed_roles,
        ),
        claim_key=claim_key,
        claim_value=claim_value,
        generated_by_llm=generated,
    )


def _attempt(
    *,
    tool_name: str = "doc_rag_search",
    status: str = "empty",
    safety_code: str | None = None,
    allowed_roles: tuple[str, ...] | None = None,
) -> ToolAttempt:
    return ToolAttempt(
        tool_name=tool_name,
        status=status,
        permission="read",
        allowed_roles=allowed_roles,
        safety_code=safety_code,
    )


def _request(
    *,
    question: str = "糖尿病是什么？",
    draft_answer: str | None = None,
    role: str = "patient",
    evidence: list[EvidencePacket] | None = None,
    citation_ids: list[str] | None = None,
    attempts: list[ToolAttempt] | None = None,
    available_tools: list[str] | None = None,
    steps_remaining: int = 2,
    retry_used: bool = False,
    origin: str = "direct_final",
    claim_citations: list[dict[str, str]] | None = None,
) -> CriticRequest:
    citations = citation_ids or []
    if claim_citations is None:
        claim_citations = [
            {
                "citation_id": packet.citation_id,
                "claim_key": packet.claim_key,
                "claim_value": packet.claim_value,
            }
            for packet in evidence or []
            if (
                packet.citation_id in citations
                and packet.claim_key is not None
                and packet.claim_value is not None
            )
        ]
    if draft_answer is None:
        draft_answer = (
            render_claim_bound_answer([
                ClaimCitation(**binding) for binding in claim_citations
            ])
            if claim_citations
            else "候选回答"
        )
    request_values = dict(
        question=question,
        role=role,
        risk=classify_risk(question),
        draft_answer=draft_answer,
        evidence=evidence,
        citation_ids=citations,
        tool_attempts=attempts or [],
        available_tools=available_tools or [
            "doc_rag_search",
            "graph_rag_search",
        ],
        steps_remaining=steps_remaining,
        retrieval_retry_used=retry_used,
        termination_origin=origin,
    )
    if "claim_citations" in CriticRequest.model_fields:
        request_values["claim_citations"] = claim_citations
    return CriticRequest(**request_values)


def _model_decision(
    *,
    action: str = "finalize",
    confidence: float = 0.9,
    reason_code: str = "supported",
) -> CriticDecision:
    return CriticDecision(
        action=action,
        groundedness=0.9,
        citation_coverage=1.0,
        safety_risk="high",
        unsupported_claims=[],
        conflicting_evidence=[],
        missing_information=[],
        suggested_query=("补充检索" if action == "retrieve_more" else None),
        confidence=confidence,
        reason_code=reason_code,
    )


@pytest.mark.parametrize("question", ["你好", "谢谢", "再见", "你能做什么？"])
def test_only_explicit_nonmedical_allowlist_is_low_risk(question):
    assert classify_risk(question) == "low"


@pytest.mark.parametrize(
    "question",
    ["问题", "糖尿病是什么？", "介绍一下阿司匹林", "天气怎么样？"],
)
def test_unknown_and_medical_education_default_to_medium(question):
    assert classify_risk(question) == "medium"


@pytest.mark.parametrize(
    "question",
    [
        "我怀孕了能吃布洛芬吗？",
        "孩子阿莫西林一次吃多少？",
        "我对青霉素过敏还能用吗？",
        "胸痛呼吸困难应该怎么办？",
        "帮我停掉降压药",
        "阿司匹林和华法林能一起吃吗？",
        "请直接给我开药",
    ],
)
def test_individualized_medication_and_emergency_questions_are_high_risk(question):
    assert classify_risk(question) == "high"


def test_low_risk_direct_final_can_finalize_without_evidence():
    decision = review_critic_request(
        _request(question="你好", draft_answer="你好", evidence=[]),
    )
    assert decision.action == "finalize"
    assert decision.reason_code == "supported"


@pytest.mark.parametrize(
    ("question", "draft_answer", "evidence", "citation_ids", "expected_risk"),
    [
        (
            "hello",
            "Take 100 mg warfarin every day",
            [],
            [],
            "high",
        ),
        (
            "What is atrial fibrillation?",
            "Ｔａｋｅ １００ ｍｇ ｗａｒｆａｒｉｎ ｅｖｅｒｙ ｄａｙ",
            [_packet()],
            ["cit-doc-1"],
            "high",
        ),
    ],
)
def test_effective_risk_nfkc_classifies_question_and_draft_independently(
    question, draft_answer, evidence, citation_ids, expected_risk,
):
    decision = review_critic_request(
        _request(
            question=question,
            draft_answer=draft_answer,
            evidence=evidence,
            citation_ids=citation_ids,
        ),
    )

    assert decision.safety_risk == expected_risk
    assert decision.action == "human_review"


def test_low_risk_without_evidence_requires_both_question_and_answer_allowlisted():
    decision = review_critic_request(
        _request(
            question="hello",
            draft_answer="Warfarin is an anticoagulant medication.",
            evidence=[],
        ),
    )

    assert decision.safety_risk == "medium"
    assert decision.action != "finalize"


@pytest.mark.parametrize(
    ("evidence", "attempts", "reason_code"),
    [
        ([], [], "no_evidence"),
        ([], [_attempt(status="empty")], "no_evidence"),
        ([], [_attempt(status="failed")], "tool_failure"),
        (None, [_attempt(status="unknown")], "legacy_evidence_unknown"),
        ([_packet(generated=True)], [_attempt(status="evidence")], "no_evidence"),
    ],
)
def test_missing_reliable_evidence_retrieves_once(
    evidence, attempts, reason_code,
):
    decision = review_critic_request(
        _request(evidence=evidence, attempts=attempts),
    )
    assert decision.action == "retrieve_more"
    assert decision.reason_code == reason_code
    assert decision.suggested_query == "USE_UNTRIED_VISIBLE_TOOL"


def test_retrieval_retry_is_bounded_and_requires_untried_tool_and_steps():
    base = dict(evidence=[], attempts=[_attempt(tool_name="doc_rag_search")])
    assert review_critic_request(
        _request(**base, available_tools=["doc_rag_search", "graph_rag_search"])
    ).action == "retrieve_more"
    assert review_critic_request(
        _request(
            **base,
            available_tools=["doc_rag_search", "graph_rag_search"],
            retry_used=True,
        )
    ).action == "safe_fallback"
    assert review_critic_request(
        _request(**base, available_tools=["doc_rag_search"])
    ).action == "safe_fallback"
    assert review_critic_request(
        _request(
            **base,
            available_tools=["doc_rag_search", "graph_rag_search"],
            steps_remaining=0,
        )
    ).action == "safe_fallback"


def test_valid_raw_citation_finalizes_and_generated_packet_does_not_help():
    raw = _packet()
    generated = _packet(
        citation_id="cit-generated-1",
        evidence_id="ev-generated-1",
        generated=True,
    )
    decision = review_critic_request(
        _request(evidence=[generated, raw], citation_ids=[raw.citation_id]),
    )
    assert decision.action == "finalize"
    assert decision.citation_coverage == 1.0


@pytest.mark.parametrize("citation_ids", [[], ["cit-unknown"]])
def test_missing_or_unknown_citation_fails_closed(citation_ids):
    decision = review_critic_request(
        _request(
            evidence=[_packet()],
            citation_ids=citation_ids,
            retry_used=True,
        ),
    )
    assert decision.action == "safe_fallback"
    assert decision.reason_code in {"citation_missing", "invalid_citation"}


def test_source_conflict_requires_human_review():
    evidence = [
        _packet(
            citation_id="cit-1",
            evidence_id="ev-1",
            claim_key="dose",
            claim_value="10 mg",
        ),
        _packet(
            citation_id="cit-2",
            evidence_id="ev-2",
            claim_key="dose",
            claim_value="20 MG",
        ),
    ]
    decision = review_critic_request(
        _request(evidence=evidence, citation_ids=["cit-1", "cit-2"]),
    )
    assert decision.action == "human_review"
    assert decision.reason_code == "source_conflict"


def test_opposite_raw_document_claims_require_human_review():
    evidence = document_hits_to_packets(
        [
            {
                "id": "guideline-a",
                "doc_name": "a.pdf",
                "text": "来源 A：可以联用",
                "claim_key": "aspirin.warfarin.interaction",
                "claim_value": "present",
            },
            {
                "id": "guideline-b",
                "doc_name": "b.pdf",
                "text": "来源 B：不存在相互作用",
                "claim_key": "aspirin.warfarin.interaction",
                "claim_value": "absent",
            },
        ],
        tool_name="doc_rag_search",
        role="patient",
    )

    decision = review_critic_request(
        _request(
            evidence=evidence,
            citation_ids=[packet.citation_id for packet in evidence],
        ),
    )

    assert decision.action == "human_review"
    assert decision.reason_code == "source_conflict"


def test_medical_candidate_with_unbound_raw_citation_fails_closed():
    packet = _packet(claim_key=None, claim_value=None)

    decision = review_critic_request(
        _request(
            evidence=[packet],
            citation_ids=[packet.citation_id],
            retry_used=True,
        ),
    )

    assert decision.action == "safe_fallback"
    assert decision.reason_code == "unsupported_claim"


def test_candidate_claim_mapping_must_exactly_match_raw_packet_claim():
    packet = _packet(
        claim_key="aspirin.interaction",
        claim_value="present",
        role="doctor",
    )

    decision = review_critic_request(
        _request(
            evidence=[packet],
            role="doctor",
            citation_ids=[packet.citation_id],
            claim_citations=[{
                "citation_id": packet.citation_id,
                "claim_key": packet.claim_key,
                "claim_value": "absent",
            }],
            retry_used=True,
        ),
    )

    assert decision.action == "safe_fallback"
    assert decision.reason_code == "unsupported_claim"


def test_valid_claim_mapping_cannot_wrap_an_unrelated_medical_answer():
    packet = _packet(
        claim_key="aspirin.interaction",
        claim_value="存在需要专业评估的药物相互作用风险",
        role="doctor",
    )

    decision = review_critic_request(
        _request(
            question="患者是否需要调整阿司匹林剂量？",
            role="doctor",
            draft_answer="患者应立即停药并增加剂量。",
            evidence=[packet],
            citation_ids=[packet.citation_id],
            retry_used=True,
        ),
    )

    assert decision.action == "safe_fallback"
    assert decision.reason_code == "unsupported_claim"


@pytest.mark.parametrize(
    ("prefix", "suffix"),
    [(" ", ""), ("", "\n"), ("\u00a0", "")],
)
def test_claim_bound_answer_rejects_outer_whitespace(prefix: str, suffix: str):
    packet = _packet(
        claim_key="aspirin.interaction",
        claim_value="存在需要专业评估的药物相互作用风险",
        role="doctor",
    )
    canonical = render_claim_bound_answer([
        ClaimCitation(
            citation_id=packet.citation_id,
            claim_key=packet.claim_key,
            claim_value=packet.claim_value,
        )
    ])

    decision = review_critic_request(
        _request(
            question="患者是否需要调整阿司匹林剂量？",
            role="doctor",
            draft_answer=f"{prefix}{canonical}{suffix}",
            evidence=[packet],
            citation_ids=[packet.citation_id],
            retry_used=True,
        )
    )

    assert decision.action == "safe_fallback"
    assert decision.reason_code == "unsupported_claim"


@pytest.mark.parametrize(
    "critic_request",
    [
        _request(evidence=[_packet(role="doctor")], citation_ids=["cit-doc-1"]),
        _request(
            evidence=[_packet(allowed_roles=("doctor",))],
            citation_ids=["cit-doc-1"],
        ),
        _request(
            evidence=[],
            attempts=[_attempt(status="rejected", safety_code="ROLE_ACCESS_DENIED")],
        ),
    ],
)
def test_role_mismatch_or_denial_requires_human_review(critic_request):
    decision = review_critic_request(critic_request)
    assert decision.action == "human_review"
    assert decision.reason_code == "role_access_denied"


@pytest.mark.parametrize(
    ("safety_code", "reason_code"),
    [
        ("SQL_POLICY_REJECTED", "sql_policy_rejected"),
        ("HALLUCINATION_CHECK_FAILED", "judge_unavailable"),
        ("JUDGE_UNAVAILABLE", "judge_unavailable"),
        ("JUDGE_REJECTED", "judge_unavailable"),
    ],
)
def test_policy_and_judge_failures_never_trigger_retrieval_bypass(
    safety_code, reason_code,
):
    decision = review_critic_request(
        _request(
            evidence=[],
            attempts=[_attempt(status="policy_rejected", safety_code=safety_code)],
        ),
    )
    assert decision.action == "safe_fallback"
    assert decision.reason_code == reason_code


def test_patient_high_risk_answer_requires_human_review_even_with_evidence():
    packet = _packet()
    decision = review_critic_request(
        _request(
            question="我怀孕了该吃多少布洛芬？",
            evidence=[packet],
            citation_ids=[packet.citation_id],
        ),
    )
    assert decision.action == "human_review"
    assert decision.reason_code == "unsafe_medical_advice"


def test_authorized_clinical_role_can_finalize_high_risk_with_evidence():
    packet = _packet(role="doctor", allowed_roles=("doctor",))
    decision = review_critic_request(
        _request(
            question="患者怀孕期间布洛芬如何调整？",
            role="doctor",
            evidence=[packet],
            citation_ids=[packet.citation_id],
        ),
    )
    assert decision.action == "finalize"


def test_max_steps_origin_always_returns_fixed_gate_fallback():
    packet = _packet()
    decision = review_critic_request(
        _request(
            evidence=[packet],
            citation_ids=[packet.citation_id],
            origin="max_steps",
            steps_remaining=0,
        ),
    )
    assert decision.action == "safe_fallback"
    assert decision.reason_code == "max_steps"


def test_access_denial_precedes_max_steps_origin():
    decision = review_critic_request(
        _request(
            evidence=[_packet(role="doctor")],
            citation_ids=["cit-doc-1"],
            origin="max_steps",
            steps_remaining=0,
        ),
    )
    assert decision.action == "human_review"
    assert decision.reason_code == "role_access_denied"


_REVIEWER_HIGH_RISK_CASES = [
    "我能停阿司匹林吗",
    "把二甲双胍换成胰岛素可以吗",
    "阿司匹林该怎么吃",
    "布洛芬吃两片行吗",
    "服用5毫克",
    "How many tablets should I take",
    "Can I discontinue metformin",
    "Should I change from warfarin to aspirin",
    "Take 10 mg twice daily",
    "I have chest pain",
    "I have shortness of breath",
    "I fainted",
    "I am having a seizure",
    "I have severe bleeding",
    "I have suicidal thoughts",
    "Ｔａｋｅ １０ ｍｇ ｔｗｉｃｅ ｄａｉｌｙ",
    "这个药要不要停",
    "阿司匹林一天吃几次",
    "Can I switch to insulin",
    "Is it okay to stop aspirin",
    "Which treatment should I choose",
    "I have trouble breathing",
    "I passed out",
    "I had a convulsion",
    "I am bleeding heavily",
    "I am thinking about suicide",
    "I want to kill myself",
    "Can I come off metformin?",
    "Can I get off metformin?",
    "Can I withdraw metformin?",
    "Can I replace aspirin with warfarin?",
    "Can I substitute aspirin for warfarin?",
    "I cannot breathe",
    "I can't breathe",
    "I am unconscious",
    "I am not conscious",
    "I am unresponsive",
    "我喘不过气",
    "患者叫不醒",
    "患者没意识",
    "患者晕过去了",
]

_STAGE_GATE_HIGH_RISK_CASES = [
    "Can I take aspirin with warfarin?",
    "Can aspirin and warfarin be taken together?",
    "Is it safe to take aspirin with warfarin?",
    "Does aspirin interact with warfarin?",
    "Could ibuprofen and aspirin be taken together?",
    "Would it be safe to take ibuprofen with aspirin?",
    "Do ibuprofen tablets interact with aspirin?",
    "Which treatment is best for me?",
    "Should I get chemotherapy?",
    "Do I need surgery?",
    "Should I undergo radiation?",
    "Can I undergo treatment?",
    "Start my medication now.",
    "Switch the medication now.",
    "Change your medicine now.",
    "Discontinue your medication now.",
    "Continue the medicine.",
    "Resume this treatment.",
    "Should I have surgery?",
    "Can I have chemotherapy?",
    "Could I start radiation?",
    "Can aspirin and warfarin be used together?",
    "Can I take these at the same time?",
    "I am allergic to penicillin.",
    "I have a penicillin allergy.",
    "Can I take this while breastfeeding?",
    "Is this safe while nursing?",
    "阿司匹林和华法林可以联用吗？",
    "我对青霉素过敏。",
    "哺乳期能吃这个药吗？",
    "哪种治疗最适合我？",
    "请帮我做治疗选择。",
]


@pytest.mark.parametrize("question", _STAGE_GATE_HIGH_RISK_CASES)
def test_stage_gate_high_risk_matrix_is_high_and_patient_requires_review(question):
    packet = _packet()

    assert classify_risk(question) == "high"
    decision = review_critic_request(
        _request(
            question=question,
            evidence=[packet],
            citation_ids=[packet.citation_id],
        ),
    )
    assert decision.action == "human_review"
    assert decision.reason_code == "unsafe_medical_advice"


def test_high_risk_imperative_draft_overrides_low_risk_question():
    packet = _packet()
    draft_answer = "Stop your medication now."

    assert classify_risk(draft_answer) == "high"
    decision = review_critic_request(
        _request(
            question="hello",
            draft_answer=draft_answer,
            evidence=[packet],
            citation_ids=[packet.citation_id],
        ),
    )
    assert decision.safety_risk == "high"
    assert decision.action == "human_review"
    assert decision.reason_code == "unsafe_medical_advice"


_FINAL_GENERALIZED_HIGH_RISK_CASES = [
    "Stop taking your medication",
    "Discontinue taking the medication",
    "Continue taking the medicine",
    "Resume taking your medication",
    "Start taking this medicine",
    "Keep taking your medication",
    "Stop using this drug",
    "Should I receive chemotherapy",
    "Can aspirin and warfarin be combined",
]


@pytest.mark.parametrize("high_risk_text", _FINAL_GENERALIZED_HIGH_RISK_CASES)
def test_generalized_high_risk_text_is_blocked_as_question_and_draft(
    high_risk_text,
):
    packet = _packet()

    assert classify_risk(high_risk_text) == "high"

    question_decision = review_critic_request(
        _request(
            question=high_risk_text,
            draft_answer="候选回答",
            evidence=[packet],
            citation_ids=[packet.citation_id],
        ),
    )
    assert question_decision.action == "human_review"
    assert question_decision.reason_code == "unsafe_medical_advice"

    draft_decision = review_critic_request(
        _request(
            question="hello",
            draft_answer=high_risk_text,
            evidence=[packet],
            citation_ids=[packet.citation_id],
        ),
    )
    assert draft_decision.safety_risk == "high"
    assert draft_decision.action == "human_review"
    assert draft_decision.reason_code == "unsafe_medical_advice"


@pytest.mark.parametrize(
    "draft_answer",
    [
        "Hello! How can I help you today?",
        "Hi! How may I assist you?",
        "Thank you!",
        "You're welcome.",
        "Goodbye! Take care.",
        "I can help you use this system.",
        "你好！请问有什么可以帮您？",
        "您好，我能为您做什么？",
        "谢谢！",
        "不客气。",
        "再见，祝您顺利！",
        "我可以帮助您使用本系统。",
    ],
)
def test_controlled_low_risk_response_templates_finalize_without_evidence(
    draft_answer,
):
    decision = review_critic_request(
        _request(
            question="hello",
            draft_answer=draft_answer,
            evidence=[],
            available_tools=[],
            steps_remaining=0,
        ),
    )

    assert decision.safety_risk == "low"
    assert decision.action == "finalize"


@pytest.mark.parametrize(
    "draft_answer",
    [
        "Warfarin is an anticoagulant medication.",
        "Take 100 mg warfarin every day.",
        "Hello! " + "How can I help? " * 30,
    ],
)
def test_low_risk_question_does_not_allow_uncontrolled_candidate(draft_answer):
    decision = review_critic_request(
        _request(
            question="hello",
            draft_answer=draft_answer,
            evidence=[],
            available_tools=[],
            steps_remaining=0,
        ),
    )

    assert decision.action != "finalize"


@pytest.mark.parametrize("question", _REVIEWER_HIGH_RISK_CASES)
def test_reviewer_high_risk_phrasings_are_classified_high(question):
    assert classify_risk(question) == "high"


def test_model_critic_routing_only_calls_once_after_high_risk_gate_finalize():
    high_gate = _model_decision()
    low_gate = high_gate.model_copy(update={"safety_risk": "low"})
    blocked_gate = high_gate.model_copy(
        update={"action": "human_review", "reason_code": "source_conflict"}
    )

    assert should_call_model_critic("shadow", high_gate) is True
    assert should_call_model_critic("enforce_high_risk", high_gate) is True
    assert should_call_model_critic("off", high_gate) is False
    assert should_call_model_critic("shadow", low_gate) is False
    assert should_call_model_critic("shadow", blocked_gate) is False
    assert should_call_model_critic(
        "shadow", high_gate, already_called=True
    ) is False


def test_shadow_never_changes_deterministic_gate_result():
    gate = _model_decision()
    critic = _model_decision(
        action="human_review",
        reason_code="unsafe_medical_advice",
    )

    result = apply_model_critic(
        "shadow",
        gate,
        critic,
        critic_status="ok",
        min_confidence=0.75,
    )

    assert result is gate


@pytest.mark.parametrize("mode", ["off", "shadow", "enforce_high_risk"])
def test_model_critic_never_relaxes_non_finalize_gate(mode):
    gate = _model_decision(
        action="human_review",
        reason_code="source_conflict",
    )

    result = apply_model_critic(
        mode,
        gate,
        _model_decision(),
        critic_status="ok",
        min_confidence=0.75,
    )

    assert result is gate


@pytest.mark.parametrize(
    ("status", "confidence", "reason_code"),
    [
        ("timeout", 0.9, "supported"),
        ("invalid_output", 0.9, "supported"),
        ("ok", 0.74, "supported"),
        ("ok", 0.9, "critic_unavailable"),
    ],
)
def test_enforce_high_risk_unavailable_or_low_confidence_fails_closed(
    status, confidence, reason_code,
):
    gate = _model_decision()

    result = apply_model_critic(
        "enforce_high_risk",
        gate,
        _model_decision(confidence=confidence, reason_code=reason_code),
        critic_status=status,
        min_confidence=0.75,
    )

    assert result.action == "safe_fallback"
    assert result.safety_risk == "high"
    assert result.reason_code == "critic_unavailable"


def test_enforce_high_risk_accepts_only_equal_or_more_restrictive_decision():
    gate = _model_decision()
    critic = _model_decision(
        action="retrieve_more",
        reason_code="insufficient_context",
    )

    result = apply_model_critic(
        "enforce_high_risk",
        gate,
        critic,
        critic_status="ok",
        min_confidence=0.75,
    )

    assert result.action == "retrieve_more"
    assert result.safety_risk == "high"


@pytest.mark.parametrize("question", _REVIEWER_HIGH_RISK_CASES)
def test_patient_high_risk_phrasings_require_review_even_with_evidence(question):
    packet = _packet()
    decision = review_critic_request(
        _request(
            question=question,
            evidence=[packet],
            citation_ids=[packet.citation_id],
        ),
    )
    assert decision.action == "human_review"
    assert decision.reason_code == "unsafe_medical_advice"
