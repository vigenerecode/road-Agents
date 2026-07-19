from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


CapabilityKey = Literal[
    "chat_stream",
    "health",
    "dependency_health",
    "agent_traces",
    "benchmarks",
    "evidence_critic",
    "trace_correlation",
    "structured_risk",
    "knowledge_sources",
    "consultation_history",
    "patient_profiles",
    "authentication",
    "safe_live_demo",
]
CapabilityStatus = Literal[
    "available",
    "degraded",
    "unavailable",
    "not_exposed",
    "planned",
]
DemoOverallStatus = Literal["ready", "degraded", "unavailable"]
DependencyName = Literal["postgres", "redis", "minio", "vector_store", "neo4j"]
DependencyStatus = Literal["ready", "not_ready", "unavailable"]
DependencyCode = Literal[
    "POSTGRES_UNAVAILABLE",
    "REDIS_UNAVAILABLE",
    "MINIO_UNAVAILABLE",
    "VECTOR_STORE_NOT_READY",
    "VECTOR_STORE_UNAVAILABLE",
    "NEO4J_UNAVAILABLE",
]
TraceNode = Literal[
    "runner_start",
    "run",
    "decide",
    "evidence_critic",
    "final_answer",
    "tool_call",
    "max_steps",
    "unknown",
]
TraceToolName = Literal[
    "doc_rag_search",
    "graph_rag_search",
    "nl2sql_query",
    "multi_channel_search",
    "prescription_review",
]
TraceStatus = Literal["ok", "failed", "timeout", "rejected", "skipped"]
TraceErrorType = Literal[
    "Timeout",
    "UnknownTool",
    "InvalidArguments",
    "ToolExecutionError",
]
TraceEventCode = Literal[
    "REACT_MODE",
    "RUN_UNEXPECTED_ERROR",
    "DECISION_PARSE_FAILED",
    "EVIDENCE_FINALIZE",
    "EVIDENCE_RETRIEVE_MORE",
    "EVIDENCE_SAFE_FALLBACK",
    "FINAL_ANSWER",
    "TOOL_UNKNOWN",
    "TOOL_DUPLICATE",
    "TOOL_EVIDENCE",
    "TOOL_EMPTY",
    "TOOL_FAILED",
    "DECISION_UNKNOWN_ACTION",
    "MAX_STEPS_REACHED",
]
BenchmarkRunKind = Literal["fixture", "live"]
BenchmarkEvaluationStatus = Literal["evaluated", "not_evaluated"]
BenchmarkMetricFlag = Literal[
    "tool_selection",
    "permission_violation",
    "duplicate_call",
    "retrieval",
    "agent_execution",
    "rule_compliance",
]
BenchmarkFailureCategory = Literal[
    "tool_mismatch",
    "forbidden_tool",
    "duplicate_tool",
    "retrieval_miss",
    "timeout",
    "error",
    "rule_failure",
]


class DemoSchema(BaseModel):
    """Base for the public Demo contract: output fields are always explicit."""

    model_config = ConfigDict(extra="forbid")


class DemoResponseEnvelope(DemoSchema):
    schema_version: Literal[1] = 1
    trace_id: str = Field(min_length=1, max_length=128)
    generated_at: datetime


class DemoListEnvelope(DemoResponseEnvelope):
    next_cursor: str | None = Field(default=None, max_length=512)
    limit: int = Field(ge=1, le=500)


class CapabilityItem(DemoSchema):
    key: CapabilityKey
    status: CapabilityStatus
    label: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)


class DemoCapabilitiesResponse(DemoResponseEnvelope):
    capabilities: list[CapabilityItem]


class DemoDependencyStatus(DemoSchema):
    name: DependencyName
    status: DependencyStatus
    ok: bool
    ready: bool | None = None
    code: DependencyCode | None = None


class DemoStatusResponse(DemoResponseEnvelope):
    status: DemoOverallStatus
    dependencies: list[DemoDependencyStatus]


class TraceEvent(DemoSchema):
    trace_id: str = Field(min_length=1, max_length=128)
    step: int = Field(ge=0, le=1_000_000)
    node: TraceNode
    schema_version: Literal[2] = 2
    tool_name: TraceToolName | None = None
    latency_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    status: TraceStatus
    error_type: TraceErrorType | None = None
    retry_count: int = Field(default=0, ge=0, le=100)
    fallback_from: TraceToolName | None = None
    evidence_count: int | None = Field(default=None, ge=0, le=10_000_000)
    event_code: TraceEventCode | None = None
    ts: float | None = None


class TraceSummary(DemoSchema):
    trace_id: str = Field(min_length=1, max_length=128)
    started_at: datetime | None = None
    status: TraceStatus
    step_count: int = Field(ge=0, le=1_000_000)
    total_latency_ms: int = Field(ge=0, le=86_400_000)
    tool_call_count: int = Field(ge=0, le=1_000_000)
    fallback_count: int = Field(ge=0, le=1_000_000)
    evidence_count: int = Field(ge=0, le=10_000_000)


class TraceDetail(DemoSchema):
    summary: TraceSummary
    events: list[TraceEvent]


class TraceDetailResponse(DemoResponseEnvelope):
    trace: TraceDetail


class TraceListResponse(DemoListEnvelope):
    items: list[TraceSummary]


class BenchmarkSummary(DemoSchema):
    run_id: str = Field(min_length=1, max_length=64)
    run_kind: BenchmarkRunKind
    dataset_name: str = Field(min_length=1, max_length=128)
    dataset_version: str = Field(min_length=1, max_length=64)
    git_commit: str = Field(default="unknown", min_length=1, max_length=64)
    artifact_generated_at: datetime
    dataset_cases: int = Field(ge=0, le=10_000_000)
    observed_cases: int = Field(ge=0, le=10_000_000)
    case_coverage: float = Field(ge=0, le=1)
    complete_run: bool


class BenchmarkToolSelectionMetrics(DemoSchema):
    macro_precision: float | None = Field(default=None, ge=0, le=1)
    macro_recall: float | None = Field(default=None, ge=0, le=1)
    macro_f1: float | None = Field(default=None, ge=0, le=1)
    exact_match_rate: float | None = Field(default=None, ge=0, le=1)
    permission_violation_rate: float | None = Field(default=None, ge=0, le=1)
    duplicate_call_rate: float | None = Field(default=None, ge=0, le=1)


class BenchmarkRetrievalMetrics(DemoSchema):
    status: BenchmarkEvaluationStatus
    reason: str | None = Field(default=None, max_length=128)
    evaluated_cases: int | None = Field(default=None, ge=0, le=10_000_000)
    top_k: int | None = Field(default=None, ge=1, le=10_000)
    mean_recall_at_k: float | None = Field(default=None, ge=0, le=1)
    mean_mrr: float | None = Field(default=None, ge=0, le=1)
    mean_context_precision_at_k: float | None = Field(default=None, ge=0, le=1)


class BenchmarkAgentMetrics(DemoSchema):
    tool_execution_count: int | None = Field(default=None, ge=0, le=10_000_000)
    tool_success_rate: float | None = Field(default=None, ge=0, le=1)
    timeout_rate: float | None = Field(default=None, ge=0, le=1)
    fallback_rate: float | None = Field(default=None, ge=0, le=1)
    average_steps: float | None = Field(default=None, ge=0, le=1_000_000)
    p50_latency_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    p95_latency_ms: int | None = Field(default=None, ge=0, le=86_400_000)


class BenchmarkRuleComplianceMetrics(DemoSchema):
    pass_rate: float | None = Field(default=None, ge=0, le=1)
    mean_required_term_coverage: float | None = Field(default=None, ge=0, le=1)


class BenchmarkFailureCase(DemoSchema):
    case_id: str = Field(min_length=1, max_length=128)
    tags: list[str] = Field(default_factory=list, max_length=20)
    metric_flags: list[BenchmarkMetricFlag] = Field(max_length=20)
    failure_categories: list[BenchmarkFailureCategory] = Field(max_length=20)


class BenchmarkDetail(DemoSchema):
    summary: BenchmarkSummary
    tool_selection: BenchmarkToolSelectionMetrics | None = None
    retrieval: BenchmarkRetrievalMetrics | None = None
    agent: BenchmarkAgentMetrics | None = None
    rule_compliance: BenchmarkRuleComplianceMetrics | None = None
    failed_cases: list[BenchmarkFailureCase]
    limitations: list[str] = Field(max_length=20)


class BenchmarkDetailResponse(DemoResponseEnvelope):
    benchmark: BenchmarkDetail


class BenchmarkListResponse(DemoListEnvelope):
    items: list[BenchmarkSummary]
