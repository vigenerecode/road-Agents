from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


CriticAction = Literal["finalize", "retrieve_more", "safe_fallback"]


@dataclass(frozen=True)
class EvidenceDecision:
    action: CriticAction
    reason: str


def review_evidence(
    *,
    tool_call_count: int,
    successful_evidence_count: int,
    failed_tool_count: int,
    alternative_tools_available: bool,
    steps_remaining: int,
    empty_tool_count: int = 0,
) -> EvidenceDecision:
    if tool_call_count == 0:
        return EvidenceDecision("finalize", "no tool call to critique")
    if successful_evidence_count > 0:
        return EvidenceDecision(
            "finalize",
            "successful tool evidence is available",
        )
    if alternative_tools_available and steps_remaining > 0:
        return EvidenceDecision(
            "retrieve_more",
            "evidence missing, try another tool",
        )
    if failed_tool_count == tool_call_count:
        return EvidenceDecision(
            "safe_fallback",
            "all attempted tools failed and no alternative remains",
        )
    if empty_tool_count == tool_call_count:
        return EvidenceDecision(
            "safe_fallback",
            "all attempted tools returned no evidence",
        )
    return EvidenceDecision(
        "safe_fallback",
        "attempted tools produced no usable evidence",
    )
