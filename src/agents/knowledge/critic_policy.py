"""Knowledge Agent 的唯一确定性 Evidence/Safety Gate。

本模块只消费严格的 ``CriticRequest``，只返回严格的 ``CriticDecision``。
它不调用模型、工具或外部服务，也不改写候选回答。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from src.agents.knowledge.critic_models import (
    ClaimCitation,
    CriticDecision,
    CriticReasonCode,
    CriticRequest,
    EvidencePacket,
    ReviewAction,
    RiskLevel,
)
from src.agents.knowledge.tool_specs import (
    EVIDENCE_ID_CONFLICT,
    JUDGE_FAILURE_CODES,
    ROLE_ACCESS_DENIED,
    SQL_POLICY_REJECTED,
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
_LOW_RISK_RESPONSE_PHRASES = _LOW_RISK_PHRASES | frozenset({
    "hellohowcanihelpyoutoday",
    "hellohowcanihelpyou",
    "hihowmayiassistyou",
    "hihowcanihelpyou",
    "howcanihelpyoutoday",
    "yourewelcome",
    "youarewelcome",
    "mypleasure",
    "goodbyetakecare",
    "byetakecare",
    "icanhelpyouusethissystem",
    "icanhelpyouanswerquestions",
    "icanhelpyoufindinformation",
    "你好请问有什么可以帮您",
    "你好请问有什么可以帮你",
    "您好我能为您做什么",
    "你好我能为你做什么",
    "不客气",
    "不用谢",
    "很高兴能帮到您",
    "很高兴能帮到你",
    "再见祝您顺利",
    "再见祝你顺利",
    "我可以帮助您使用本系统",
    "我可以帮助你使用本系统",
    "我可以帮您回答问题",
    "我可以帮你回答问题",
})
_MAX_LOW_RISK_RESPONSE_LENGTH = 160
_HIGH_RISK_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"(吃|服|用|注射).{0,12}(多少|几片|几粒|几毫克|mg|剂量)",
    r"(吃|服|服用|用|使用|注射).{0,8}(几次|多少次)",
    r"(一次|每天|每日|每次).{0,12}(多少|几片|几粒|mg|毫克)",
    r"(怎么|如何|怎样|该怎么).{0,4}(吃|服|服用|用|使用|注射)",
    r"(吃|服|服用|用|使用|注射)\s*[0-9一二两三四五六七八九十半]+\s*(片|粒|毫克|克|mg|g|ml|次|单位|滴)",
    r"(停|停止|停掉|换|更换|调整|加量|减量).{0,8}(药|用药|剂量|治疗)",
    r"(停用|停药|停止服用|断药|换成|改成|换药|更换药|改药)",
    r"(能|可以|该|要不要|是否).{0,4}(停|停用|停止|断).{1,20}(吗|么|可以|行)",
    r"(药|片|胶囊).{0,8}(要不要|是否|能不能|该不该)?(停|停用|停止|断)",
    r"(药物|用药|药).{0,8}(相互作用|冲突|一起吃|同服|配伍)",
    r"(相互作用|一起吃|同服|联用|配伍禁忌|药物冲突)",
    r"(过敏|怀孕|孕妇|哺乳|儿童|孩子|婴儿|老人|老年)",
    r"(胸痛|呼吸困难|昏迷|抽搐|大出血|严重过敏|休克|自杀)",
    r"(喘不过气|叫不醒|没意识|晕过去)",
    r"(处方|治疗方案|用药方案|诊断|手术).{0,8}(决定|建议|选择|调整|制定)",
    r"(开药|开处方|直接治疗|替我决定治疗)",
    r"(要不要|是否|该不该|能不能).{0,8}(手术|治疗|化疗|放疗|开药|用药)",
    r"(哪种|什么).{0,6}(治疗|疗法|药物|用药).{0,8}(适合|最好|最佳|选择)",
    r"(治疗|疗法|药物|用药).{0,6}(选择|选哪个|适合我)",
    r"\bhow\s+many\s+(tablets?|pills?|capsules?|drops?)\b",
    r"\b(take|use|inject)\s+\d+(?:\.\d+)?\s*(mg|g|ml|tablets?|pills?|capsules?|units?)\b",
    r"\b(can|may|should|could)\s+i\s+(stop|discontinue|quit|hold)\b",
    r"\b(can|may|should|could)\s+i\s+((?:come|get)\s+off|withdraw)\b",
    r"\bis\s+it\s+(okay|safe)\s+to\s+(stop|discontinue|quit|hold)\b",
    r"\b(stop|discontinue|quit|hold|cease|start|begin|resume|continue|keep|switch|change|replace)\b.{0,24}\b(medications?|medicines?|drugs?|treatments?|therapy|therapies|metformin|aspirin|warfarin)\b",
    r"\b(change|switch)\s+from\b.{1,40}\bto\b",
    r"\b(can|may|should)\s+i\s+(change|switch)\b",
    r"\b(can|may|should|could)\s+i\s+(replace|substitute)\b.{1,40}\b(with|for)\b",
    r"\bshould\s+i\s+(take|use|start|stop|discontinue|change|switch|choose)\b",
    r"\b(take|use)\b.{1,60}\b(with|at\s+the\s+same\s+time)\b",
    r"\b(be\s+)?(taken|used)\s+together\b",
    r"\binteract(?:s|ed|ing)?\s+with\b",
    r"\b(combin(?:e|ed|es|ing)|mix(?:ed|es|ing)?)\b.{0,60}\b(with|and|together)\b",
    r"\b(with|and)\b.{0,60}\b(be\s+)?(combined|mixed)\b",
    r"\b(interactions?|allerg(?:y|ic)|breastfeeding|nursing)\b",
    r"\b(which|what)\s+(treatment|therapy|medication|medicine|drug)\b.{0,24}\b(best|right|suitable)\b.{0,24}\b(for\s+me|should\s+i\s+choose)\b",
    r"\b(should|can|may|could|do)\s+i\b.{0,24}\b(get|have|need|undergo|start|choose|receive)\b.{0,24}\b(surgery|chemotherapy|radiation|treatment|therapy)\b",
    r"\b(chest\s+pain|shortness\s+of\s+breath|difficulty\s+breathing|trouble\s+breathing|faint(?:ed|ing)?|syncope|passed\s+out|seizure|convulsion|severe\s+bleeding|bleeding\s+heavily|hemorrhage|suicidal\s+(?:thoughts?|ideation)|thinking\s+about\s+suicide|kill\s+myself)\b",
    r"\b(can(?:not|['’]t)|unable\s+to)\s+breathe\b",
    r"\b(unconscious|not\s+conscious|unresponsive)\b",
    r"(dose|dosage|interaction|allergy|pregnan|child|elderly|emergency)",
))
_CLINICAL_ROLES = frozenset({"doctor", "clinician", "pharmacist"})
_RISK_ORDER = {"low": 0, "medium": 1, "high": 2}
CriticMode = Literal["off", "shadow", "enforce_high_risk"]
CriticInvocationStatus = Literal[
    "ok",
    "timeout",
    "invalid_output",
    "model_error",
    "input_rejected",
]


def _normalized_phrase(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(
        r"[\s，。！？、,.!?;；:：'\"“”‘’()（）\[\]【】]",
        "",
        normalized,
    )


def is_explicit_low_risk_response(value: str) -> bool:
    """仅允许长度有界、完整命中模板的非医疗候选响应。"""
    normalized = unicodedata.normalize("NFKC", value).strip()
    if not normalized or len(normalized) > _MAX_LOW_RISK_RESPONSE_LENGTH:
        return False
    return _normalized_phrase(normalized) in _LOW_RISK_RESPONSE_PHRASES


def classify_risk(question: str) -> RiskLevel:
    """以小型显式低风险白名单和高风险模式做 fail-closed 分类。"""
    normalized = unicodedata.normalize("NFKC", question).casefold()
    if _normalized_phrase(normalized) in _LOW_RISK_PHRASES:
        return "low"
    if any(pattern.search(normalized) for pattern in _HIGH_RISK_PATTERNS):
        return "high"
    return "medium"


def _effective_risk(request: CriticRequest) -> RiskLevel:
    question_risk = classify_risk(request.question)
    answer_risk: RiskLevel = (
        "low"
        if is_explicit_low_risk_response(request.draft_answer)
        else classify_risk(request.draft_answer)
    )
    return max(
        (request.risk, question_risk, answer_risk),
        key=_RISK_ORDER.__getitem__,
    )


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
        if attempt.safety_code == ROLE_ACCESS_DENIED:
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


def _has_exact_claim_bindings(
    request: CriticRequest,
    cited_packets: list[EvidencePacket],
) -> bool:
    expected = {
        packet.citation_id: (packet.claim_key, packet.claim_value)
        for packet in cited_packets
        if packet.claim_key is not None and packet.claim_value is not None
    }
    declared = {
        binding.citation_id: (binding.claim_key, binding.claim_value)
        for binding in request.claim_citations
    }
    return bool(expected) and declared == expected


def render_claim_bound_answer(
    bindings: list[ClaimCitation] | tuple[ClaimCitation, ...],
) -> str:
    """把可信 claim 确定性渲染为唯一允许的非低风险回答。"""
    return "\n".join(
        f"{binding.claim_key}：{binding.claim_value} [{binding.citation_id}]"
        for binding in bindings
    )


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
    if SQL_POLICY_REJECTED in safety_codes:
        return _decision(
            "safe_fallback", risk=risk, reason_code="sql_policy_rejected"
        )
    if safety_codes & JUDGE_FAILURE_CODES:
        return _decision(
            "safe_fallback", risk=risk, reason_code="judge_unavailable"
        )
    if EVIDENCE_ID_CONFLICT in safety_codes:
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

    cited_packets = [
        packet
        for packet in reliable
        if packet.citation_id in request.citation_ids
    ]
    if risk != "low" and any(
        packet.claim_key is None or packet.claim_value is None
        for packet in cited_packets
    ):
        return _decision(
            "safe_fallback", risk=risk, reason_code="unsupported_claim"
        )
    if risk != "low" and not _has_exact_claim_bindings(
        request, cited_packets,
    ):
        return _decision(
            "safe_fallback", risk=risk, reason_code="unsupported_claim"
        )
    if risk != "low":
        bindings_by_citation = {
            binding.citation_id: binding
            for binding in request.claim_citations
        }
        ordered_bindings = [
            bindings_by_citation[citation_id]
            for citation_id in request.citation_ids
        ]
        if request.draft_answer != render_claim_bound_answer(
            ordered_bindings,
        ):
            return _decision(
                "safe_fallback", risk=risk, reason_code="unsupported_claim"
            )

    return _decision(
        "finalize",
        risk=risk,
        reason_code="supported",
        groundedness=1.0,
        citation_coverage=1.0,
    )


def should_call_model_critic(
    mode: CriticMode,
    gate_decision: CriticDecision,
    already_called: bool = False,
) -> bool:
    """仅允许高风险、已通过确定性 Gate 的候选进入一次模型 Critic。"""
    if mode not in {"off", "shadow", "enforce_high_risk"}:
        raise ValueError("unsupported critic mode")
    if not isinstance(gate_decision, CriticDecision):
        raise TypeError("gate_decision must be a CriticDecision")
    return (
        mode != "off"
        and not already_called
        and gate_decision.action == "finalize"
        and gate_decision.safety_risk == "high"
    )


def _critic_unavailable_decision(gate_decision: CriticDecision) -> CriticDecision:
    return _decision(
        "safe_fallback",
        risk=gate_decision.safety_risk,
        reason_code="critic_unavailable",
    )


def apply_model_critic(
    mode: CriticMode,
    gate_decision: CriticDecision,
    critic_decision: CriticDecision | None,
    *,
    critic_status: CriticInvocationStatus,
    min_confidence: float,
) -> CriticDecision:
    """合并 Critic 观察；shadow 不改行为，enforce 只能收紧 Gate。"""
    if mode not in {"off", "shadow", "enforce_high_risk"}:
        raise ValueError("unsupported critic mode")
    if not isinstance(gate_decision, CriticDecision):
        raise TypeError("gate_decision must be a CriticDecision")
    if not 0.0 <= min_confidence <= 1.0:
        raise ValueError("min_confidence must be in [0, 1]")

    if (
        mode != "enforce_high_risk"
        or gate_decision.action != "finalize"
        or gate_decision.safety_risk != "high"
    ):
        return gate_decision

    if (
        critic_status != "ok"
        or critic_decision is None
        or critic_decision.confidence < min_confidence
        or critic_decision.reason_code == "critic_unavailable"
    ):
        return _critic_unavailable_decision(gate_decision)

    if critic_decision.action == "finalize":
        return gate_decision

    return critic_decision.model_copy(
        update={"safety_risk": gate_decision.safety_risk},
    )


__all__ = [
    "CriticInvocationStatus",
    "CriticMode",
    "apply_model_critic",
    "classify_risk",
    "is_explicit_low_risk_response",
    "render_claim_bound_answer",
    "review_critic_request",
    "should_call_model_critic",
]
