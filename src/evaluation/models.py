from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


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

Role = Literal["patient", "doctor", "pharmacist", "operator", "admin"]
RunKind = Literal["fixture", "live"]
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

    @model_validator(mode="after")
    def validate_tool_sets_do_not_overlap(self) -> "BenchmarkCase":
        overlap = set(self.expected_tools) & set(self.forbidden_tools)
        if overlap:
            names = ", ".join(sorted(overlap))
            raise ValueError(f"expected and forbidden tools overlap: {names}")
        return self


class BenchmarkObservation(BaseModel):
    case_id: str = Field(min_length=1)
    run_kind: RunKind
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

    @field_validator("tool_calls")
    @classmethod
    def validate_tool_calls(cls, values: list[str]) -> list[str]:
        return _ensure_known_tools(values)

    @model_validator(mode="after")
    def validate_steps_cover_tool_calls(self) -> "BenchmarkObservation":
        if self.steps < len(self.tool_calls):
            raise ValueError("steps must be greater than or equal to tool calls")
        return self


class RunMetadata(BaseModel):
    run_id: str = Field(min_length=1)
    dataset_name: str = Field(min_length=1)
    dataset_version: str = Field(min_length=1)
    run_kind: RunKind
    git_commit: str = Field(min_length=1)
    generated_at: datetime
    evaluator_version: str = "1.0"
    model: str | None = None
    embedding_model: str | None = None
    top_k: int = Field(default=5, ge=1)
