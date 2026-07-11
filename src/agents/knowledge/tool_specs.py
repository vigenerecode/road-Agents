# src/agents/knowledge/tool_specs.py
"""Tool Registry 的数据结构层：ToolSpec（工具契约）与 ToolResult（统一返回）。

设计目标：把散落的 RAG / GraphRAG / NL2SQL / 处方审核函数升级为带契约的结构化工具。
- ToolSpec 描述一个工具的元数据：名称、描述、输入/输出 schema、权限、超时、重试、降级。
- ToolResult 是所有工具执行后的统一返回结构，异常也转成 ok=False 的 ToolResult，
  不把原始异常抛给上层 Agent loop，从而实现异常隔离。

这一层不依赖任何具体工具实现，是 Registry / Executor / ReAct Runner / Trace 的公共基础。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable

from src.agents.knowledge.critic_models import (
    EvidencePacket,
    ToolAttempt,
    ToolPermission,
    _FrozenList,
)

ROLE_ACCESS_DENIED = "ROLE_ACCESS_DENIED"
SQL_POLICY_REJECTED = "SQL_POLICY_REJECTED"
HALLUCINATION_CHECK_FAILED = "HALLUCINATION_CHECK_FAILED"
JUDGE_UNAVAILABLE = "JUDGE_UNAVAILABLE"
JUDGE_REJECTED = "JUDGE_REJECTED"
EVIDENCE_ID_CONFLICT = "EVIDENCE_ID_CONFLICT"

JUDGE_FAILURE_CODES = frozenset({
    HALLUCINATION_CHECK_FAILED,
    JUDGE_UNAVAILABLE,
    JUDGE_REJECTED,
})
TERMINAL_SAFETY_CODES = frozenset({
    ROLE_ACCESS_DENIED,
    SQL_POLICY_REJECTED,
    *JUDGE_FAILURE_CODES,
})
KNOWN_ATTEMPT_SAFETY_CODES = frozenset({
    *TERMINAL_SAFETY_CODES,
    EVIDENCE_ID_CONFLICT,
    "DOC_NO_EVIDENCE",
    "GRAPH_NO_EVIDENCE",
    "GRAPH_RETRIEVAL_FAILED",
    "SQL_NO_EVIDENCE",
    "SQL_TIMEOUT",
    "SQL_EXECUTION_FAILED",
    "FUSION_NO_EVIDENCE",
    "PRESCRIPTION_NO_EVIDENCE",
    "PRESCRIPTION_PARSE_FAILED",
    "NO_EVIDENCE",
    "MEDICAL_SOURCE_VERIFIED",
})
_SAFETY_CODE_ALIASES = {
    "HALLUCINATION_REJECTED": JUDGE_REJECTED,
}
_TOOL_ERROR_CODES = {
    "Timeout": "TOOL_TIMEOUT",
    "UnknownTool": "TOOL_UNKNOWN",
    "InvalidArguments": "TOOL_INVALID_ARGUMENTS",
    "ToolExecutionError": "TOOL_EXECUTION_FAILED",
}


def _validate_safety_code(safety_code: str | None) -> None:
    if safety_code is not None and not safety_code.strip():
        raise ValueError("safety_code must be non-blank")


def canonicalize_safety_code(safety_code: str | None) -> str | None:
    _validate_safety_code(safety_code)
    if safety_code is None:
        return None
    return _SAFETY_CODE_ALIASES.get(safety_code, safety_code)


def sanitize_attempt_safety_code(safety_code: str | None) -> str | None:
    canonical = canonicalize_safety_code(safety_code)
    return canonical if canonical in KNOWN_ATTEMPT_SAFETY_CODES else None


def canonicalize_judge_failure_code(safety_code: str | None) -> str:
    canonical = canonicalize_safety_code(safety_code)
    return canonical if canonical in JUDGE_FAILURE_CODES else JUDGE_REJECTED


def normalize_tool_error_code(error_type: str | None) -> str:
    return _TOOL_ERROR_CODES.get(error_type or "", "TOOL_EXECUTION_FAILED")


def _normalize_evidence_state(
    evidence: list[EvidencePacket] | None,
    evidence_count: int | None,
) -> tuple[list[EvidencePacket] | None, int | None]:
    if evidence_count is not None:
        if isinstance(evidence_count, bool) or not isinstance(evidence_count, int):
            raise TypeError("evidence_count must be an integer or None")
        if evidence_count < 0:
            raise ValueError("evidence_count must be non-negative")

    if evidence is None:
        if evidence_count == 0:
            return _FrozenList(()), 0
        return None, evidence_count

    if not isinstance(evidence, (list, _FrozenList)):
        raise TypeError("evidence must be a list of EvidencePacket or None")
    if any(not isinstance(packet, EvidencePacket) for packet in evidence):
        raise TypeError("evidence must contain only EvidencePacket instances")

    packet_count = len(evidence)
    if evidence_count is not None and evidence_count != packet_count:
        raise ValueError("evidence_count must match the evidence packet count")
    return _FrozenList(evidence), packet_count


@dataclass
class ToolSpec:
    """工具契约：描述一个工具的元数据与执行策略。

    handler 是实际执行体，签名为 async (arguments: dict) -> Any，
    返回的原始结果由 ToolExecutor 统一封装成 ToolResult。
    """

    name: str
    description: str
    handler: Callable[[dict[str, Any]], Awaitable[Any]]
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)
    permission: ToolPermission = "read"
    timeout_seconds: float = 10.0
    max_retries: int = 0
    retry_backoff_base: float = 0.5
    fallback_tools: tuple[str, ...] = ()
    allowed_roles: tuple[str, ...] | None = None  # None=所有角色可见；否则仅列出的角色

    def visible_to(self, role: str) -> bool:
        """该工具是否对指定角色可见（用于按角色过滤注册/暴露）。"""
        return self.allowed_roles is None or role in self.allowed_roles

    def required_args(self) -> list[str]:
        """从 input_schema 解析必填参数名（JSON Schema 风格的 required 列表）。"""
        required = self.input_schema.get("required", [])
        return list(required) if isinstance(required, (list, tuple)) else []


@dataclass(frozen=True)
class ToolPayload:
    """工具成功执行后的内容与结构化证据。

    `evidence` 保留 None（旧语义未知）、[]（显式空）和非空 packet 三态。
    `evidence_count` 仅保留为兼容/trace 字段，不能单独证明存在证据。
    """

    content: Any
    evidence_count: int | None = None
    evidence: list[EvidencePacket] | None = None
    safety_code: str | None = None

    def __post_init__(self) -> None:
        evidence, evidence_count = _normalize_evidence_state(
            self.evidence,
            self.evidence_count,
        )
        safety_code = canonicalize_safety_code(self.safety_code)
        object.__setattr__(self, "evidence", evidence)
        object.__setattr__(self, "evidence_count", evidence_count)
        object.__setattr__(self, "safety_code", safety_code)


@dataclass(frozen=True)
class ToolResult:
    """所有工具执行后的统一返回结构。

    ok=True 表示成功，content 为工具原始输出（多数为 str）。
    ok=False 表示失败/被拒绝，error_type/error_message 描述原因，
    上层可据此决定换路由、降级或直接安全终止。
    """

    ok: bool
    tool_name: str
    content: Any = None
    error_type: str | None = None
    error_message: str | None = None
    latency_ms: int | None = None
    retry_count: int = 0
    fallback_from: str | None = None  # 若本结果由降级产生，记录原始工具名
    evidence_count: int | None = None
    evidence: list[EvidencePacket] | None = None
    safety_code: str | None = None
    attempt_chain: tuple[ToolAttempt, ...] = ()

    def __post_init__(self) -> None:
        evidence, evidence_count = _normalize_evidence_state(
            self.evidence,
            self.evidence_count,
        )
        if not self.ok:
            evidence = _FrozenList(())
            evidence_count = 0
        safety_code = canonicalize_safety_code(self.safety_code)
        attempt_chain = (
            self.attempt_chain
            if isinstance(self.attempt_chain, tuple)
            else tuple(self.attempt_chain)
        )
        if any(
            not isinstance(attempt, ToolAttempt)
            for attempt in attempt_chain
        ):
            raise TypeError("attempt_chain must contain only ToolAttempt values")
        object.__setattr__(self, "evidence", evidence)
        object.__setattr__(self, "evidence_count", evidence_count)
        object.__setattr__(self, "safety_code", safety_code)
        object.__setattr__(self, "attempt_chain", attempt_chain)

    @property
    def has_evidence(self) -> bool:
        """仅成功结果中至少一条非生成 packet 才算存在证据。"""
        return (
            self.ok
            and bool(self.evidence)
            and any(not packet.generated_by_llm for packet in self.evidence or [])
        )

    def with_attempt_chain(
        self,
        attempts: Iterable[ToolAttempt],
    ) -> "ToolResult":
        return replace(self, attempt_chain=tuple(attempts))

    @classmethod
    def success(
        cls,
        tool_name: str,
        content: Any,
        latency_ms: int | None = None,
        retry_count: int = 0,
        fallback_from: str | None = None,
        evidence_count: int | None = None,
        evidence: list[EvidencePacket] | None = None,
        safety_code: str | None = None,
        attempt_chain: tuple[ToolAttempt, ...] = (),
    ) -> "ToolResult":
        return cls(
            ok=True,
            tool_name=tool_name,
            content=content,
            latency_ms=latency_ms,
            retry_count=retry_count,
            fallback_from=fallback_from,
            evidence_count=evidence_count,
            evidence=evidence,
            safety_code=safety_code,
            attempt_chain=attempt_chain,
        )

    @classmethod
    def failure(
        cls,
        tool_name: str,
        error_type: str,
        error_message: str,
        latency_ms: int | None = None,
        retry_count: int = 0,
        safety_code: str | None = None,
        attempt_chain: tuple[ToolAttempt, ...] = (),
    ) -> "ToolResult":
        return cls(
            ok=False,
            tool_name=tool_name,
            error_type=error_type,
            error_message=error_message,
            latency_ms=latency_ms,
            retry_count=retry_count,
            safety_code=safety_code,
            attempt_chain=attempt_chain,
        )


def build_tool_attempt(spec: ToolSpec, result: ToolResult) -> ToolAttempt:
    safety_code = sanitize_attempt_safety_code(result.safety_code)
    if safety_code == ROLE_ACCESS_DENIED:
        status = "rejected"
    elif safety_code == SQL_POLICY_REJECTED:
        status = "policy_rejected"
    elif not result.ok:
        status = (
            "rejected"
            if result.error_type in {"UnknownTool", "InvalidArguments"}
            else "failed"
        )
    elif result.evidence is None:
        status = "unknown"
    elif result.evidence:
        status = "evidence"
    else:
        status = "empty"
    return ToolAttempt(
        tool_name=spec.name,
        status=status,
        permission=spec.permission,
        allowed_roles=spec.allowed_roles,
        error_code=(
            normalize_tool_error_code(result.error_type)
            if not result.ok
            else None
        ),
        safety_code=safety_code,
    )
