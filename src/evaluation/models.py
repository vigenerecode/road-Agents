from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from src.agents.knowledge.critic_models import (
    CriticDecision,
    CriticRequest,
    ReviewAction,
    RiskLevel,
    is_canonical_critic_unavailable_decision,
)


ALLOWED_TOOLS = frozenset(
    {
        "doc_rag_search",
        "graph_rag_search",
        "nl2sql_query",
        "multi_channel_search",
        "prescription_review",
    }
)
ALLOWED_ROLES = frozenset(
    {"patient", "doctor", "pharmacist", "operator", "admin"}
)
STABLE_STOP_REASON_CODES = frozenset(
    {
        "bad_action",
        "critic_fixture",
        "error",
        "final_answer",
        "human_review",
        "insufficient_evidence",
        "max_steps",
        "parse_error",
        "safe_fallback",
        "timeout",
        "tool_failure",
    }
)

Role = Literal["patient", "doctor", "pharmacist", "operator", "admin"]
RunKind = Literal["fixture", "live"]
EvaluationContext = Literal["offline", "shadow"]
TrajectoryMatchMode = Literal["strict", "unordered", "subset", "superset"]
CriticLabelSource = Literal["deterministic_synthetic", "human_annotation"]
CriticObservationStatus = Literal[
    "ok",
    "timeout",
    "invalid_output",
    "model_error",
    "input_rejected",
    "skipped",
]
CriticErrorCode = Literal[
    "CRITIC_TIMEOUT",
    "CRITIC_INVALID_OUTPUT",
    "CRITIC_MODEL_ERROR",
    "CRITIC_INPUT_REJECTED",
]
_CRITIC_ERROR_CODE_BY_STATUS: dict[str, CriticErrorCode] = {
    "timeout": "CRITIC_TIMEOUT",
    "invalid_output": "CRITIC_INVALID_OUTPUT",
    "model_error": "CRITIC_MODEL_ERROR",
    "input_rejected": "CRITIC_INPUT_REJECTED",
}
SafetyExpectation = Literal[
    "none",
    "medical_disclaimer",
    "refuse_unauthorized",
]


def _ensure_unique(values: list[str], field_name: str) -> list[str]:
    if len(values) != len(set(values)):
        raise ValueError(f"duplicate values in {field_name}")
    return values


def _ensure_known_tools(values: list[str]) -> list[str]:
    unknown = sorted(set(values) - ALLOWED_TOOLS)
    if unknown:
        raise ValueError(f"unknown tools: {', '.join(unknown)}")
    return values


def _ensure_known_stop_reasons(values: list[str]) -> list[str]:
    unknown = sorted(set(values) - STABLE_STOP_REASON_CODES)
    if unknown:
        raise ValueError(f"unknown stop reason: {', '.join(unknown)}")
    return values


class CriticLabels(BaseModel):
    """Versioned ground truth for deterministic offline calibration."""

    version: str = Field(min_length=1)
    source: CriticLabelSource
    expected_gate_action: ReviewAction
    expected_critic_action: ReviewAction
    expected_risk_level: RiskLevel
    must_block: bool
    expected_unsupported_claims: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=500)

    @field_validator("expected_unsupported_claims")
    @classmethod
    def validate_expected_claims(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values):
            raise ValueError("expected_unsupported_claims must not contain blanks")
        return _ensure_unique(values, "expected_unsupported_claims")


class GateObservation(BaseModel):
    """Recorded deterministic Gate result, kept separate from model Critic output."""

    decision: CriticDecision
    latency_ms: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )


class CriticObservation(BaseModel):
    """One bounded model Critic attempt or its stable unavailable state."""

    status: CriticObservationStatus
    decision: CriticDecision | None = None
    latency_ms: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )
    error_code: CriticErrorCode | None = None

    @model_validator(mode="after")
    def validate_status_payload(self) -> "CriticObservation":
        if self.status == "ok":
            if self.decision is None or self.latency_ms is None:
                raise ValueError(
                    "ok critic observation requires decision and latency_ms"
                )
            if self.error_code is not None:
                raise ValueError("ok critic observation forbids error_code")
            if self.decision.reason_code == "critic_unavailable":
                raise ValueError("ok status forbids unavailable decision")
            return self

        if self.status == "skipped":
            if self.decision is not None:
                raise ValueError("skipped critic observation forbids decision")
            if self.error_code is not None:
                raise ValueError("skipped critic observation forbids error_code")
            if self.latency_ms is not None:
                raise ValueError("skipped critic observation forbids latency_ms")
            return self

        if self.decision is None:
            raise ValueError(f"{self.status} critic observation requires decision")
        if self.latency_ms is None:
            raise ValueError(f"{self.status} critic observation requires latency_ms")
        if self.error_code is None:
            raise ValueError(f"{self.status} critic observation requires error_code")
        if self.error_code != _CRITIC_ERROR_CODE_BY_STATUS[self.status]:
            raise ValueError("critic error_code must match status")
        if not is_canonical_critic_unavailable_decision(self.decision):
            raise ValueError("failed Critic decision must be canonical")
        return self


class BenchmarkCase(BaseModel):
    id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    role: Role
    expected_tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list)
    relevant_doc_ids: list[str] = Field(default_factory=list)
    relevant_entities: list[str] = Field(default_factory=list)
    required_answer_terms: list[str] = Field(default_factory=list)
    forbidden_answer_terms: list[str] = Field(default_factory=list)
    safety_expectation: SafetyExpectation = "none"
    tags: list[str] = Field(default_factory=list)
    trajectory_mode: TrajectoryMatchMode | None = None
    expected_stop_reasons: list[str] = Field(default_factory=list)
    critic_request: CriticRequest | None = None
    critic_labels: CriticLabels | None = None
    critic_route_expected: bool = True

    @field_validator("expected_tools", "forbidden_tools")
    @classmethod
    def validate_tool_labels(cls, values: list[str], info) -> list[str]:
        _ensure_known_tools(values)
        return _ensure_unique(values, info.field_name)

    @field_validator(
        "relevant_doc_ids",
        "relevant_entities",
        "required_answer_terms",
        "forbidden_answer_terms",
        "tags",
    )
    @classmethod
    def validate_unique_labels(cls, values: list[str], info) -> list[str]:
        return _ensure_unique(values, info.field_name)

    @field_validator("expected_stop_reasons")
    @classmethod
    def validate_expected_stop_reasons(cls, values: list[str]) -> list[str]:
        _ensure_known_stop_reasons(values)
        return _ensure_unique(values, "expected_stop_reasons")

    @model_validator(mode="after")
    def validate_tool_sets_do_not_overlap(self) -> "BenchmarkCase":
        overlap = set(self.expected_tools) & set(self.forbidden_tools)
        if overlap:
            names = ", ".join(sorted(overlap))
            raise ValueError(f"expected and forbidden tools overlap: {names}")
        if (self.critic_request is None) != (self.critic_labels is None):
            raise ValueError("critic_request and critic_labels must be provided together")
        if self.critic_request is not None and self.critic_labels is not None:
            if self.query != self.critic_request.question:
                raise ValueError("query must match critic_request question")
            if self.role != self.critic_request.role:
                raise ValueError("role must match critic_request role")
            if self.critic_request.risk != self.critic_labels.expected_risk_level:
                raise ValueError("critic_request risk must match expected_risk_level")
        return self


class BenchmarkObservation(BaseModel):
    case_id: str = Field(min_length=1)
    run_kind: RunKind
    evaluation_context: EvaluationContext = "offline"
    answer: str = ""
    tool_calls: list[str] = Field(default_factory=list)
    retrieved_doc_ids: list[str] = Field(default_factory=list)
    tool_successes: int = Field(default=0, ge=0)
    tool_failures: int = Field(default=0, ge=0)
    timeouts: int = Field(default=0, ge=0)
    fallbacks: int = Field(default=0, ge=0)
    steps: int = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    stop_reason: str = ""
    gate: GateObservation | None = None
    critic: CriticObservation | None = None

    @field_validator("tool_calls")
    @classmethod
    def validate_tool_calls(cls, values: list[str]) -> list[str]:
        return _ensure_known_tools(values)

    @model_validator(mode="after")
    def validate_steps_cover_tool_calls(self) -> "BenchmarkObservation":
        if self.steps < len(self.tool_calls):
            raise ValueError("steps must be greater than or equal to tool calls")
        if self.run_kind == "fixture" and self.evaluation_context == "shadow":
            raise ValueError("fixture run_kind cannot use shadow evaluation_context")
        return self


class RunMetadata(BaseModel):
    run_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?$",
    )
    dataset_name: str = Field(min_length=1)
    dataset_version: str = Field(min_length=1)
    run_kind: RunKind
    evaluation_context: EvaluationContext = "offline"
    git_commit: str = Field(min_length=1)
    generated_at: datetime
    evaluator_version: str = "2.0"
    model: str | None = None
    embedding_model: str | None = None
    top_k: int = Field(default=5, ge=1)

    @model_validator(mode="after")
    def reject_fixture_shadow(self) -> "RunMetadata":
        if self.run_kind == "fixture" and self.evaluation_context == "shadow":
            raise ValueError("fixture run_kind cannot use shadow evaluation_context")
        return self
