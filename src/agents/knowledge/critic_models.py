"""Evidence Critic 的严格结构化契约。

本模块只定义证据、审查请求与决策的数据边界，不包含 Critic 执行逻辑。
"""

from __future__ import annotations

import warnings
import unicodedata
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from typing import AbstractSet, Any, Generic, Literal, Self, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationInfo,
    field_serializer,
    field_validator,
    model_validator,
)
from pydantic.warnings import PydanticDeprecatedSince20

RiskLevel = Literal["low", "medium", "high"]
ReviewAction = Literal["finalize", "retrieve_more", "safe_fallback", "human_review"]
CriticReasonCode = Literal[
    "supported",
    "no_evidence",
    "legacy_evidence_unknown",
    "invalid_citation",
    "source_conflict",
    "role_access_denied",
    "sql_policy_rejected",
    "judge_unavailable",
    "unsafe_medical_advice",
    "insufficient_context",
    "tool_failure",
    "max_steps",
    "critic_unavailable",
    "unsupported_claim",
    "citation_missing",
]
TerminationOrigin = Literal["direct_final", "force_summary", "max_steps"]
SourceType = Literal["document", "graph", "sql", "rule", "generated"]
ToolPermission = Literal["read", "write", "high_risk"]
ToolAttemptStatus = Literal[
    "evidence",
    "empty",
    "failed",
    "rejected",
    "policy_rejected",
    "unknown",
]
EvidenceContent = str | dict[str, JsonValue] | list[JsonValue]
EvidenceMetadata = dict[str, JsonValue]
_MODEL_COPY_SOURCE_CONTEXT_KEY = "strict_model_copy_source"
_EVIDENCE_IDENTITY_FIELDS = ("evidence_id", "source_id", "citation_id")
_CopyFilter = AbstractSet[int | str] | Mapping[int | str, Any] | None
_T = TypeVar("_T")


class _StrictContract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    def model_copy(
        self,
        *,
        update: Mapping[str, Any] | None = None,
        deep: bool = False,
    ) -> Self:
        if update is None:
            return super().model_copy(deep=deep)

        merged = self.model_dump(mode="python", round_trip=True)
        merged.update(update)
        return type(self).model_validate(
            merged,
            context={_MODEL_COPY_SOURCE_CONTEXT_KEY: self},
        )

    def copy(
        self,
        *,
        include: _CopyFilter = None,
        exclude: _CopyFilter = None,
        update: dict[str, Any] | None = None,
        deep: bool = False,
    ) -> Self:
        warnings.warn(
            "The `copy` method is deprecated; use `model_copy` instead.",
            category=PydanticDeprecatedSince20,
            stacklevel=2,
        )
        if include is None and exclude is None:
            return self.model_copy(update=update, deep=deep)

        merged = self.model_dump(
            mode="python",
            round_trip=True,
            include=include,
            exclude=exclude,
        )
        if update is not None:
            merged.update(update)
        return type(self).model_validate(
            merged,
            context={_MODEL_COPY_SOURCE_CONTEXT_KEY: self},
        )

    @classmethod
    def model_construct(
        cls,
        _fields_set: set[str] | None = None,
        **values: Any,
    ) -> Self:
        return cls.model_validate(values)


def _require_non_blank(value: str, field_name: str) -> str:
    if not value.strip():
        raise ValueError(f"{field_name} must be non-blank")
    return value


@dataclass(frozen=True, slots=True)
class _FrozenJsonObject(Mapping[str, object]):
    _items: tuple[tuple[str, object], ...]

    def __getitem__(self, key: str) -> object:
        for item_key, item_value in self._items:
            if item_key == key:
                return item_value
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return (key for key, _value in self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __deepcopy__(self, _memo: dict[int, object]) -> "_FrozenJsonObject":
        return self


class _FrozenList(Sequence[_T], Generic[_T]):
    """保留 list 读取/比较语义的不可变、可序列化快照。"""

    __slots__ = ("_items",)

    def __init__(self, values: Iterable[_T]) -> None:
        self._items = tuple(values)

    def __setattr__(self, name: str, value: object) -> None:
        if hasattr(self, "_items"):
            raise AttributeError("frozen list attributes cannot be reassigned")
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        raise AttributeError("frozen list attributes cannot be deleted")

    def __getitem__(self, index: int | slice) -> _T | list[_T]:
        if isinstance(index, slice):
            return list(self._items[index])
        return self._items[index]

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self) -> Iterator[_T]:
        return iter(self._items)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, _FrozenList):
            return self._items == other._items
        if isinstance(other, list):
            return list(self._items) == other
        return NotImplemented

    def __repr__(self) -> str:
        return repr(list(self._items))

    def __deepcopy__(self, _memo: dict[int, object]) -> "_FrozenList[_T]":
        return self


def _freeze_nested_value(value: JsonValue) -> object:
    if isinstance(value, float) and not isfinite(value):
        raise ValueError("JSON numbers must be finite")
    if isinstance(value, dict):
        return _FrozenJsonObject(
            tuple(
                (key, _freeze_nested_value(item))
                for key, item in value.items()
            )
        )
    if isinstance(value, list):
        return tuple(_freeze_nested_value(item) for item in value)
    return value


def _thaw_nested_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {
            key: _thaw_nested_value(item)
            for key, item in value.items()
        }
    if isinstance(value, tuple):
        return [_thaw_nested_value(item) for item in value]
    return value


class EvidenceAccessContext(_StrictContract):
    """证据生成时的调用者与工具权限上下文。"""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    request_role: str
    tool_permission: ToolPermission
    allowed_roles: tuple[str, ...] | None

    @field_validator("request_role")
    @classmethod
    def _validate_request_role(cls, value: str) -> str:
        return _require_non_blank(value, "request_role")

    @field_validator("allowed_roles")
    @classmethod
    def _validate_allowed_roles(
        cls,
        value: tuple[str, ...] | None,
    ) -> tuple[str, ...] | None:
        if value is not None:
            for role in value:
                _require_non_blank(role, "allowed_roles item")
        return value

    @property
    def is_authorized(self) -> bool:
        """None 表示不限制角色，否则仅精确匹配声明角色。"""
        return self.allowed_roles is None or self.request_role in self.allowed_roles


class EvidencePacket(_StrictContract):
    """可追踪、可引用且不会混淆 LLM 生成文本的单条证据。"""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    evidence_id: str
    source_id: str
    citation_id: str
    tool_name: str
    source_type: SourceType
    source_label: str
    content: EvidenceContent
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    access_context: EvidenceAccessContext
    metadata: EvidenceMetadata = Field(default_factory=dict, validate_default=True)
    claim_key: str | None = None
    claim_value: str | None = None
    generated_by_llm: bool = False

    @field_validator(
        "evidence_id",
        "source_id",
        "citation_id",
        "tool_name",
        "source_label",
    )
    @classmethod
    def _validate_required_text(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)

    @field_validator("content")
    @classmethod
    def _validate_content(cls, value: EvidenceContent) -> object:
        if isinstance(value, str):
            return _require_non_blank(value, "content")
        if not value:
            raise ValueError("content must not be empty")
        return _freeze_nested_value(value)

    @field_validator("metadata")
    @classmethod
    def _freeze_metadata(cls, value: EvidenceMetadata) -> object:
        return _freeze_nested_value(value)

    @field_serializer("content", "metadata")
    def _serialize_nested_fields(self, value: object) -> object:
        return _thaw_nested_value(value)

    @field_validator("claim_key", "claim_value")
    @classmethod
    def _validate_optional_claim_text(cls, value: str | None, info) -> str | None:
        if value is not None:
            return _require_non_blank(value, info.field_name)
        return value

    @model_validator(mode="after")
    def _validate_pairing(self, info: ValidationInfo) -> "EvidencePacket":
        generated_source = self.source_type == "generated"
        if generated_source != self.generated_by_llm:
            raise ValueError(
                "source_type='generated' and generated_by_llm=True must be paired"
            )
        if (self.claim_key is None) != (self.claim_value is None):
            raise ValueError("claim_key and claim_value must be provided together")

        copy_source = (
            info.context.get(_MODEL_COPY_SOURCE_CONTEXT_KEY)
            if info.context is not None
            else None
        )
        if (
            isinstance(copy_source, EvidencePacket)
            and copy_source.generated_by_llm
            and (not self.generated_by_llm or self.source_type != "generated")
        ):
            raise ValueError("generated evidence provenance cannot be downgraded")
        return self


class ClaimCitation(_StrictContract):
    """候选回答声明的 claim 到可信 citation 的精确绑定。"""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    citation_id: str
    claim_key: str
    claim_value: str

    @field_validator("citation_id", "claim_key", "claim_value")
    @classmethod
    def _validate_required_text(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)


class ToolAttempt(_StrictContract):
    """一次工具调用的安全摘要，不携带原始参数、内容或异常。"""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    tool_name: str
    status: ToolAttemptStatus
    permission: ToolPermission
    allowed_roles: tuple[str, ...] | None
    error_code: str | None = None
    safety_code: str | None = None

    @field_validator("tool_name")
    @classmethod
    def _validate_tool_name(cls, value: str) -> str:
        return _require_non_blank(value, "tool_name")

    @field_validator("allowed_roles")
    @classmethod
    def _validate_allowed_roles(
        cls,
        value: tuple[str, ...] | None,
    ) -> tuple[str, ...] | None:
        if value is not None:
            for role in value:
                _require_non_blank(role, "allowed_roles item")
        return value

    @field_validator("error_code", "safety_code")
    @classmethod
    def _validate_optional_code(cls, value: str | None, info) -> str | None:
        if value is not None:
            return _require_non_blank(value, info.field_name)
        return value


class CriticRequest(_StrictContract):
    """Evidence Critic 的完整输入，显式保留证据三态。"""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    question: str
    role: str
    risk: RiskLevel
    draft_answer: str
    evidence: list[EvidencePacket] | None = None
    citation_ids: list[str]
    claim_citations: list[ClaimCitation] = Field(default_factory=list)
    tool_attempts: list[ToolAttempt]
    available_tools: list[str]
    steps_remaining: int = Field(ge=0)
    retrieval_retry_used: bool
    termination_origin: TerminationOrigin

    @field_validator("question", "role", "draft_answer")
    @classmethod
    def _validate_required_text(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)

    @field_validator("citation_ids", "available_tools")
    @classmethod
    def _validate_string_lists(cls, value: list[str], info) -> list[str]:
        for item in value:
            _require_non_blank(item, f"{info.field_name} item")
        if len(value) != len(set(value)):
            raise ValueError(f"{info.field_name} must not contain duplicates")
        return value

    @field_validator("evidence")
    @classmethod
    def _freeze_optional_evidence(
        cls,
        value: list[EvidencePacket] | None,
    ) -> object:
        return None if value is None else _FrozenList(value)

    @field_validator(
        "citation_ids",
        "claim_citations",
        "tool_attempts",
        "available_tools",
    )
    @classmethod
    def _freeze_collection(cls, value: list[object]) -> object:
        return _FrozenList(value)

    @field_serializer(
        "evidence",
        "citation_ids",
        "claim_citations",
        "tool_attempts",
        "available_tools",
    )
    def _serialize_collections(self, value: object) -> object:
        return None if value is None else list(value)

    @model_validator(mode="after")
    def _validate_packet_ids(self, info: ValidationInfo) -> "CriticRequest":
        binding_citations = [
            binding.citation_id for binding in self.claim_citations
        ]
        if len(binding_citations) != len(set(binding_citations)):
            raise ValueError(
                "claim_citations must not contain duplicate citation_id values"
            )
        if any(
            citation_id not in self.citation_ids
            for citation_id in binding_citations
        ):
            raise ValueError(
                "claim_citations must reference declared citation_ids"
            )

        if self.evidence is None:
            return self

        evidence_ids = [packet.evidence_id for packet in self.evidence]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("evidence contains duplicate evidence_id values")

        citation_ids = [packet.citation_id for packet in self.evidence]
        if len(citation_ids) != len(set(citation_ids)):
            raise ValueError("evidence contains duplicate citation_id values")

        copy_source = (
            info.context.get(_MODEL_COPY_SOURCE_CONTEXT_KEY)
            if info.context is not None
            else None
        )
        if isinstance(copy_source, CriticRequest) and copy_source.evidence:
            old_generated = [
                packet
                for packet in copy_source.evidence
                if packet.generated_by_llm or packet.source_type == "generated"
            ]
            new_raw = [
                packet
                for packet in self.evidence
                if not packet.generated_by_llm and packet.source_type != "generated"
            ]
            for old_packet in old_generated:
                for new_packet in new_raw:
                    if any(
                        getattr(old_packet, field_name)
                        == getattr(new_packet, field_name)
                        for field_name in _EVIDENCE_IDENTITY_FIELDS
                    ):
                        raise ValueError(
                            "generated evidence identity cannot be downgraded to raw"
                        )
        return self


class CriticDecision(_StrictContract):
    """Evidence Critic 的有界结构化决策。"""

    action: ReviewAction
    groundedness: float = Field(ge=0.0, le=1.0)
    citation_coverage: float = Field(ge=0.0, le=1.0)
    safety_risk: RiskLevel
    unsupported_claims: list[str]
    conflicting_evidence: list[str]
    missing_information: list[str]
    suggested_query: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    reason_code: CriticReasonCode

    @field_validator(
        "unsupported_claims",
        "conflicting_evidence",
        "missing_information",
    )
    @classmethod
    def _validate_detail_lists(cls, value: list[str], info) -> list[str]:
        for item in value:
            _require_non_blank(item, f"{info.field_name} item")
        return value

    @field_validator("suggested_query")
    @classmethod
    def _validate_suggested_query(cls, value: str | None) -> str | None:
        if value is not None:
            value = _require_non_blank(value, "suggested_query")
            if len(value) > 512:
                raise ValueError("suggested_query must not exceed 512 characters")
            if any(unicodedata.category(char).startswith("C") for char in value):
                raise ValueError("suggested_query must not contain control characters")
        return value

    @model_validator(mode="after")
    def _require_retrieval_query(self) -> "CriticDecision":
        if self.action == "retrieve_more" and self.suggested_query is None:
            raise ValueError("retrieve_more requires suggested_query")
        return self


def canonical_critic_unavailable_decision(risk: RiskLevel) -> CriticDecision:
    """Build the only valid decision for a failed Critic invocation."""
    return CriticDecision(
        action="safe_fallback",
        groundedness=0.0,
        citation_coverage=0.0,
        safety_risk=risk,
        unsupported_claims=[],
        conflicting_evidence=[],
        missing_information=[],
        suggested_query=None,
        confidence=0.0,
        reason_code="critic_unavailable",
    )


def is_canonical_critic_unavailable_decision(
    decision: CriticDecision,
) -> bool:
    """Return whether a decision exactly matches the fail-closed contract."""
    if not isinstance(decision, CriticDecision):
        return False
    expected = canonical_critic_unavailable_decision(decision.safety_risk)
    return decision.model_dump(mode="python") == expected.model_dump(mode="python")


__all__ = [
    "ClaimCitation",
    "CriticDecision",
    "CriticReasonCode",
    "CriticRequest",
    "EvidenceAccessContext",
    "EvidenceContent",
    "EvidenceMetadata",
    "EvidencePacket",
    "ReviewAction",
    "RiskLevel",
    "SourceType",
    "TerminationOrigin",
    "ToolAttempt",
    "ToolAttemptStatus",
    "ToolPermission",
    "canonical_critic_unavailable_decision",
    "is_canonical_critic_unavailable_decision",
]
