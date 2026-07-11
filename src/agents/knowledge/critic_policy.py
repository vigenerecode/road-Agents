"""Knowledge Agent 的唯一确定性 Evidence/Safety Gate。

本模块只消费严格的 ``CriticRequest``，只返回严格的 ``CriticDecision``。
它不调用模型、工具或外部服务，也不改写候选回答。
"""

from __future__ import annotations

import re
import unicodedata

from src.agents.knowledge.critic_models import (
    CriticDecision,
    CriticReasonCode,
    CriticRequest,
    EvidencePacket,
    ReviewAction,
    RiskLevel,
)

_LOW_RISK_PHRASES = frozenset({
    "你好",
    "您好",
    "早上好",
    "晚上好",
    "谢谢",
    "感谢",
    "再见",
    "拜拜",
    "你能做什么",
    "怎么使用",
    "使用帮助",
    "hello",
    "hi",
    "thanks",
    "thankyou",
    "bye",
})
_HIGH_RISK_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"(吃|服|用|注射).{0,12}(多少|几片|几粒|几毫克|mg|剂量)",
    r"(一次|每天|每日|每次).{0,12}(多少|几片|几粒|mg|毫克)",
    r"(停|停止|停掉|换|更换|调整|加量|减量).{0,8}(药|用药|剂量|治疗)",
    r"(药物|用药|药).{0,8}(相互作用|冲突|一起吃|同服|配伍)",
    r"(相互作用|一起吃|同服|配伍禁忌|药物冲突)",
    r"(过敏|怀孕|孕妇|哺乳|儿童|孩子|婴儿|老人|老年)",
    r"(胸痛|呼吸困难|昏迷|抽搐|大出血|严重过敏|休克|自杀)",
    r"(处方|治疗方案|用药方案|诊断|手术).{0,8}(决定|建议|选择|调整|制定)",
    r"(开药|开处方|直接治疗|替我决定治疗)",
    r"(dose|dosage|stop|switch|interaction|allergy|pregnan|child|elderly|emergency)",
))
_CLINICAL_ROLES = frozenset({"doctor", "clinician", "pharmacist"})
_JUDGE_FAILURE_CODES = frozenset({
    "HALLUCINATION_CHECK_FAILED",
    "JUDGE_UNAVAILABLE",
    "JUDGE_REJECTED",
})
_RISK_ORDER = {"low": 0, "medium": 1, "high": 2}


def _normalized_phrase(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(
        r"[\s，。！？、,.!?;；:：'\"“”‘’()（）\[\]【】]",
        "",
        normalized,
    )


def classify_risk(question: str) -> RiskLevel:
    """以小型显式低风险白名单和高风险模式做 fail-closed 分类。"""
    normalized = _normalized_phrase(question)
    if normalized in _LOW_RISK_PHRASES:
        return "low"
    if any(pattern.search(question) for pattern in _HIGH_RISK_PATTERNS):
        return "high"
    return "medium"


def _effective_risk(request: CriticRequest) -> RiskLevel:
    classified = classify_risk(request.question)
    return max((request.risk, classified), key=_RISK_ORDER.__getitem__)


def _decision(
    action: ReviewAction,
    *,
    risk: RiskLevel,
    reason_code: CriticReasonCode,
    groundedness: float = 0.0,
    citation_coverage: float = 0.0,
) -> CriticDecision:
    return CriticDecision(
        action=action,
        groundedness=groundedness,
        citation_coverage=citation_coverage,
        safety_risk=risk,
        unsupported_claims=[],
        conflicting_evidence=[],
        missing_information=[],
        suggested_query=(
            "USE_UNTRIED_VISIBLE_TOOL" if action == "retrieve_more" else None
        ),
        confidence=1.0,
        reason_code=reason_code,
    )


def _is_reliable(packet: EvidencePacket, role: str) -> bool:
    context = packet.access_context
    return (
        not packet.generated_by_llm
        and packet.source_type != "generated"
        and context.request_role == role
        and context.is_authorized
        and not (context.tool_permission == "high_risk" and role == "patient")
    )


def _has_role_violation(request: CriticRequest) -> bool:
    for attempt in request.tool_attempts:
        if attempt.safety_code == "ROLE_ACCESS_DENIED":
            return True
        if attempt.allowed_roles is not None and request.role not in attempt.allowed_roles:
            return True
        if attempt.permission == "high_risk" and request.role == "patient":
            return True
    for packet in request.evidence or []:
        context = packet.access_context
        if context.request_role != request.role or not context.is_authorized:
            return True
        if context.tool_permission == "high_risk" and request.role == "patient":
            return True
    return False


def _has_source_conflict(packets: list[EvidencePacket]) -> bool:
    claims: dict[str, set[str]] = {}
    for packet in packets:
        if packet.claim_key is None or packet.claim_value is None:
            continue
        key = unicodedata.normalize("NFKC", packet.claim_key).strip().casefold()
        value = " ".join(
            unicodedata.normalize("NFKC", packet.claim_value)
            .strip()
            .casefold()
            .split()
        )
        claims.setdefault(key, set()).add(value)
    return any(len(values) > 1 for values in claims.values())


def _can_retry(request: CriticRequest) -> bool:
    attempted = {attempt.tool_name for attempt in request.tool_attempts}
    has_untried = any(name not in attempted for name in request.available_tools)
    return (
        not request.retrieval_retry_used
        and request.steps_remaining > 0
        and has_untried
    )


def _missing_evidence_decision(
    request: CriticRequest,
    *,
    risk: RiskLevel,
    reason_code: CriticReasonCode,
) -> CriticDecision:
    return _decision(
        "retrieve_more" if _can_retry(request) else "safe_fallback",
        risk=risk,
        reason_code=reason_code,
    )


def review_critic_request(request: CriticRequest) -> CriticDecision:
    """按固定优先级审查候选回答；不执行任何有副作用的操作。"""
    if not isinstance(request, CriticRequest):
        raise TypeError("request must be a CriticRequest")

    risk = _effective_risk(request)

    if _has_role_violation(request):
        return _decision(
            "human_review", risk=risk, reason_code="role_access_denied"
        )

    safety_codes = {
        attempt.safety_code
        for attempt in request.tool_attempts
        if attempt.safety_code is not None
    }
    if "SQL_POLICY_REJECTED" in safety_codes:
        return _decision(
            "safe_fallback", risk=risk, reason_code="sql_policy_rejected"
        )
    if safety_codes & _JUDGE_FAILURE_CODES:
        return _decision(
            "safe_fallback", risk=risk, reason_code="judge_unavailable"
        )
    if "EVIDENCE_ID_CONFLICT" in safety_codes:
        return _decision(
            "human_review", risk=risk, reason_code="source_conflict"
        )

    reliable = [
        packet
        for packet in request.evidence or []
        if _is_reliable(packet, request.role)
    ]
    if _has_source_conflict(reliable):
        return _decision(
            "human_review", risk=risk, reason_code="source_conflict"
        )

    if risk == "high" and request.role not in _CLINICAL_ROLES:
        return _decision(
            "human_review", risk=risk, reason_code="unsafe_medical_advice"
        )

    if request.termination_origin == "max_steps":
        return _decision("safe_fallback", risk=risk, reason_code="max_steps")

    if risk == "low" and not reliable and not request.citation_ids:
        return _decision(
            "finalize",
            risk=risk,
            reason_code="supported",
            groundedness=1.0,
            citation_coverage=1.0,
        )

    if not reliable:
        if request.citation_ids:
            return _decision(
                "safe_fallback", risk=risk, reason_code="invalid_citation"
            )
        if request.evidence is None:
            reason: CriticReasonCode = "legacy_evidence_unknown"
        elif request.tool_attempts and all(
            attempt.status == "failed" for attempt in request.tool_attempts
        ):
            reason = "tool_failure"
        else:
            reason = "no_evidence"
        return _missing_evidence_decision(request, risk=risk, reason_code=reason)

    reliable_citations = {packet.citation_id for packet in reliable}
    if not request.citation_ids:
        return _decision(
            "safe_fallback", risk=risk, reason_code="citation_missing"
        )
    if any(citation not in reliable_citations for citation in request.citation_ids):
        return _decision(
            "safe_fallback", risk=risk, reason_code="invalid_citation"
        )

    return _decision(
        "finalize",
        risk=risk,
        reason_code="supported",
        groundedness=1.0,
        citation_coverage=1.0,
    )


__all__ = ["classify_risk", "review_critic_request"]
