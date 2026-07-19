import type {
  BENCHMARK_EVALUATION_STATUSES,
  BENCHMARK_FAILURE_CATEGORIES,
  BENCHMARK_METRIC_FLAGS,
  BENCHMARK_RUN_KINDS,
  CAPABILITY_KEYS,
  CAPABILITY_STATUSES,
  DEMO_OVERALL_STATUSES,
  DEPENDENCY_CODES,
  DEPENDENCY_NAMES,
  DEPENDENCY_STATUSES,
  TRACE_ERROR_TYPES,
  TRACE_EVENT_CODES,
  TRACE_NODES,
  TRACE_STATUSES,
  TRACE_TOOL_NAMES,
} from './demo.contract'

export type CapabilityKey = (typeof CAPABILITY_KEYS)[number]
export type CapabilityStatus = (typeof CAPABILITY_STATUSES)[number]
export type DemoOverallStatus = (typeof DEMO_OVERALL_STATUSES)[number]
export type DependencyName = (typeof DEPENDENCY_NAMES)[number]
export type DependencyStatus = (typeof DEPENDENCY_STATUSES)[number]
export type DependencyCode = (typeof DEPENDENCY_CODES)[number]
export type TraceNode = (typeof TRACE_NODES)[number]
export type TraceToolName = (typeof TRACE_TOOL_NAMES)[number]
export type TraceStatus = (typeof TRACE_STATUSES)[number]
export type TraceErrorType = (typeof TRACE_ERROR_TYPES)[number]
export type TraceEventCode = (typeof TRACE_EVENT_CODES)[number]
export type BenchmarkRunKind = (typeof BENCHMARK_RUN_KINDS)[number]
export type BenchmarkEvaluationStatus =
  (typeof BENCHMARK_EVALUATION_STATUSES)[number]
export type BenchmarkMetricFlag = (typeof BENCHMARK_METRIC_FLAGS)[number]
export type BenchmarkFailureCategory =
  (typeof BENCHMARK_FAILURE_CATEGORIES)[number]

export interface DemoResponseEnvelope {
  schema_version: 1
  trace_id: string
  generated_at: string
}

export interface DemoListEnvelope extends DemoResponseEnvelope {
  next_cursor: string | null
  limit: number
}

export interface CapabilityItem {
  key: CapabilityKey
  status: CapabilityStatus
  label: string
  description: string
}

export interface DemoCapabilitiesResponse extends DemoResponseEnvelope {
  capabilities: CapabilityItem[]
}

export interface DemoDependencyStatus {
  name: DependencyName
  status: DependencyStatus
  ok: boolean
  ready: boolean | null
  code: DependencyCode | null
}

export interface DemoStatusResponse extends DemoResponseEnvelope {
  status: DemoOverallStatus
  dependencies: DemoDependencyStatus[]
}

export interface TraceEvent {
  trace_id: string
  step: number
  node: TraceNode
  schema_version: 2
  tool_name: TraceToolName | null
  latency_ms: number | null
  status: TraceStatus
  error_type: TraceErrorType | null
  retry_count: number
  fallback_from: TraceToolName | null
  evidence_count: number | null
  event_code: TraceEventCode | null
  ts: number | null
}

export interface TraceSummary {
  trace_id: string
  started_at: string | null
  status: TraceStatus
  step_count: number
  total_latency_ms: number
  tool_call_count: number
  fallback_count: number
  evidence_count: number
}

export interface TraceDetail {
  summary: TraceSummary
  events: TraceEvent[]
}

export interface TraceDetailResponse extends DemoResponseEnvelope {
  trace: TraceDetail
}

export interface TraceListResponse extends DemoListEnvelope {
  items: TraceSummary[]
}

export interface BenchmarkSummary {
  run_id: string
  run_kind: BenchmarkRunKind
  dataset_name: string
  dataset_version: string
  git_commit: string
  artifact_generated_at: string
  dataset_cases: number
  observed_cases: number
  case_coverage: number
  complete_run: boolean
}

export interface BenchmarkToolSelectionMetrics {
  macro_precision: number | null
  macro_recall: number | null
  macro_f1: number | null
  exact_match_rate: number | null
  permission_violation_rate: number | null
  duplicate_call_rate: number | null
}

export interface BenchmarkRetrievalMetrics {
  status: BenchmarkEvaluationStatus
  reason: string | null
  evaluated_cases: number | null
  top_k: number | null
  mean_recall_at_k: number | null
  mean_mrr: number | null
  mean_context_precision_at_k: number | null
}

export interface BenchmarkAgentMetrics {
  tool_execution_count: number | null
  tool_success_rate: number | null
  timeout_rate: number | null
  fallback_rate: number | null
  average_steps: number | null
  p50_latency_ms: number | null
  p95_latency_ms: number | null
}

export interface BenchmarkRuleComplianceMetrics {
  pass_rate: number | null
  mean_required_term_coverage: number | null
}

export interface BenchmarkFailureCase {
  case_id: string
  tags: string[]
  metric_flags: BenchmarkMetricFlag[]
  failure_categories: BenchmarkFailureCategory[]
}

export interface BenchmarkDetail {
  summary: BenchmarkSummary
  tool_selection: BenchmarkToolSelectionMetrics | null
  retrieval: BenchmarkRetrievalMetrics | null
  agent: BenchmarkAgentMetrics | null
  rule_compliance: BenchmarkRuleComplianceMetrics | null
  failed_cases: BenchmarkFailureCase[]
  limitations: string[]
}

export interface BenchmarkDetailResponse extends DemoResponseEnvelope {
  benchmark: BenchmarkDetail
}

export interface BenchmarkListResponse extends DemoListEnvelope {
  items: BenchmarkSummary[]
}

export interface DemoRequestOptions {
  signal?: AbortSignal
}

export interface DemoListQuery {
  limit?: number
  cursor?: string
}
