import type {
  BenchmarkAgentMetrics,
  BenchmarkDetail,
  BenchmarkDetailResponse,
  BenchmarkFailureCase,
  BenchmarkListResponse,
  BenchmarkRetrievalMetrics,
  BenchmarkRuleComplianceMetrics,
  BenchmarkSummary,
  BenchmarkToolSelectionMetrics,
  CapabilityItem,
  DemoCapabilitiesResponse,
  DemoDependencyStatus,
  DemoResponseEnvelope,
  DemoStatusResponse,
  TraceDetailResponse,
  TraceEvent,
  TraceListResponse,
  TraceSummary,
} from './demo.types'

export const CAPABILITY_KEYS = [
  'chat_stream',
  'health',
  'dependency_health',
  'agent_traces',
  'benchmarks',
  'evidence_critic',
  'trace_correlation',
  'structured_risk',
  'knowledge_sources',
  'consultation_history',
  'patient_profiles',
  'authentication',
  'safe_live_demo',
] as const
export const CAPABILITY_STATUSES = [
  'available',
  'degraded',
  'unavailable',
  'not_exposed',
  'planned',
] as const
export const DEMO_OVERALL_STATUSES = [
  'ready',
  'degraded',
  'unavailable',
] as const
export const DEPENDENCY_NAMES = [
  'postgres',
  'redis',
  'minio',
  'vector_store',
  'neo4j',
] as const
export const DEPENDENCY_STATUSES = [
  'ready',
  'not_ready',
  'unavailable',
] as const
export const DEPENDENCY_CODES = [
  'POSTGRES_UNAVAILABLE',
  'REDIS_UNAVAILABLE',
  'MINIO_UNAVAILABLE',
  'VECTOR_STORE_NOT_READY',
  'VECTOR_STORE_UNAVAILABLE',
  'NEO4J_UNAVAILABLE',
] as const
export const TRACE_NODES = [
  'runner_start',
  'run',
  'decide',
  'evidence_critic',
  'final_answer',
  'tool_call',
  'max_steps',
  'unknown',
] as const
export const TRACE_TOOL_NAMES = [
  'doc_rag_search',
  'graph_rag_search',
  'nl2sql_query',
  'multi_channel_search',
  'prescription_review',
] as const
export const TRACE_STATUSES = [
  'ok',
  'failed',
  'timeout',
  'rejected',
  'skipped',
] as const
export const TRACE_ERROR_TYPES = [
  'Timeout',
  'UnknownTool',
  'InvalidArguments',
  'ToolExecutionError',
] as const
export const TRACE_EVENT_CODES = [
  'REACT_MODE',
  'RUN_UNEXPECTED_ERROR',
  'DECISION_PARSE_FAILED',
  'EVIDENCE_FINALIZE',
  'EVIDENCE_RETRIEVE_MORE',
  'EVIDENCE_SAFE_FALLBACK',
  'FINAL_ANSWER',
  'TOOL_UNKNOWN',
  'TOOL_DUPLICATE',
  'TOOL_EVIDENCE',
  'TOOL_EMPTY',
  'TOOL_FAILED',
  'DECISION_UNKNOWN_ACTION',
  'MAX_STEPS_REACHED',
] as const
export const BENCHMARK_RUN_KINDS = ['fixture', 'live'] as const
export const BENCHMARK_EVALUATION_STATUSES = [
  'evaluated',
  'not_evaluated',
] as const
export const BENCHMARK_METRIC_FLAGS = [
  'tool_selection',
  'permission_violation',
  'duplicate_call',
  'retrieval',
  'agent_execution',
  'rule_compliance',
] as const
export const BENCHMARK_FAILURE_CATEGORIES = [
  'tool_mismatch',
  'forbidden_tool',
  'duplicate_tool',
  'retrieval_miss',
  'timeout',
  'error',
  'rule_failure',
] as const

class SchemaMismatchError extends Error {}

export function parseCapabilities(payload: unknown): DemoCapabilitiesResponse {
  const value = strictRecord(payload, [
    'schema_version',
    'trace_id',
    'generated_at',
    'capabilities',
  ])
  return {
    ...parseEnvelope(value),
    capabilities: arrayValue(value.capabilities, parseCapability),
  }
}

function parseCapability(payload: unknown): CapabilityItem {
  const value = strictRecord(payload, ['key', 'status', 'label', 'description'])
  return {
    key: enumValue(value.key, CAPABILITY_KEYS),
    status: enumValue(value.status, CAPABILITY_STATUSES),
    label: stringValue(value.label, 1, 80),
    description: stringValue(value.description, 1, 300),
  }
}

export function parseStatus(payload: unknown): DemoStatusResponse {
  const value = strictRecord(payload, [
    'schema_version',
    'trace_id',
    'generated_at',
    'status',
    'dependencies',
  ])
  return {
    ...parseEnvelope(value),
    status: enumValue(value.status, DEMO_OVERALL_STATUSES),
    dependencies: arrayValue(value.dependencies, parseDependency),
  }
}

function parseDependency(payload: unknown): DemoDependencyStatus {
  const value = strictRecord(payload, ['name', 'status', 'ok', 'ready', 'code'])
  return {
    name: enumValue(value.name, DEPENDENCY_NAMES),
    status: enumValue(value.status, DEPENDENCY_STATUSES),
    ok: booleanValue(value.ok),
    ready: nullable(value.ready, booleanValue),
    code: nullable(value.code, (item) => enumValue(item, DEPENDENCY_CODES)),
  }
}

export function parseTraceList(payload: unknown): TraceListResponse {
  const value = strictRecord(payload, [
    'schema_version',
    'trace_id',
    'generated_at',
    'next_cursor',
    'limit',
    'items',
  ])
  return {
    ...parseListEnvelope(value),
    items: arrayValue(value.items, parseTraceSummary),
  }
}

export function parseTraceDetail(payload: unknown): TraceDetailResponse {
  const value = strictRecord(payload, [
    'schema_version',
    'trace_id',
    'generated_at',
    'trace',
  ])
  const trace = strictRecord(value.trace, ['summary', 'events'])
  return {
    ...parseEnvelope(value),
    trace: {
      summary: parseTraceSummary(trace.summary),
      events: arrayValue(trace.events, parseTraceEvent),
    },
  }
}

function parseTraceSummary(payload: unknown): TraceSummary {
  const value = strictRecord(payload, [
    'trace_id',
    'started_at',
    'status',
    'step_count',
    'total_latency_ms',
    'tool_call_count',
    'fallback_count',
    'evidence_count',
  ])
  return {
    trace_id: stringValue(value.trace_id, 1, 128),
    started_at: nullable(value.started_at, datetimeValue),
    status: enumValue(value.status, TRACE_STATUSES),
    step_count: integerValue(value.step_count, 0, 1_000_000),
    total_latency_ms: integerValue(value.total_latency_ms, 0, 86_400_000),
    tool_call_count: integerValue(value.tool_call_count, 0, 1_000_000),
    fallback_count: integerValue(value.fallback_count, 0, 1_000_000),
    evidence_count: integerValue(value.evidence_count, 0, 10_000_000),
  }
}

function parseTraceEvent(payload: unknown): TraceEvent {
  const value = strictRecord(payload, [
    'trace_id',
    'step',
    'node',
    'schema_version',
    'tool_name',
    'latency_ms',
    'status',
    'error_type',
    'retry_count',
    'fallback_from',
    'evidence_count',
    'event_code',
    'ts',
  ])
  return {
    trace_id: stringValue(value.trace_id, 1, 128),
    step: integerValue(value.step, 0, 1_000_000),
    node: enumValue(value.node, TRACE_NODES),
    schema_version: literalNumber(value.schema_version, 2),
    tool_name: nullable(value.tool_name, (item) =>
      enumValue(item, TRACE_TOOL_NAMES),
    ),
    latency_ms: nullable(value.latency_ms, (item) =>
      integerValue(item, 0, 86_400_000),
    ),
    status: enumValue(value.status, TRACE_STATUSES),
    error_type: nullable(value.error_type, (item) =>
      enumValue(item, TRACE_ERROR_TYPES),
    ),
    retry_count: integerValue(value.retry_count, 0, 100),
    fallback_from: nullable(value.fallback_from, (item) =>
      enumValue(item, TRACE_TOOL_NAMES),
    ),
    evidence_count: nullable(value.evidence_count, (item) =>
      integerValue(item, 0, 10_000_000),
    ),
    event_code: nullable(value.event_code, (item) =>
      enumValue(item, TRACE_EVENT_CODES),
    ),
    ts: nullable(value.ts, finiteNumberValue),
  }
}

export function parseBenchmarkList(payload: unknown): BenchmarkListResponse {
  const value = strictRecord(payload, [
    'schema_version',
    'trace_id',
    'generated_at',
    'next_cursor',
    'limit',
    'items',
  ])
  return {
    ...parseListEnvelope(value),
    items: arrayValue(value.items, parseBenchmarkSummary),
  }
}

export function parseBenchmarkDetail(payload: unknown): BenchmarkDetailResponse {
  const value = strictRecord(payload, [
    'schema_version',
    'trace_id',
    'generated_at',
    'benchmark',
  ])
  return {
    ...parseEnvelope(value),
    benchmark: parseBenchmark(value.benchmark),
  }
}

function parseBenchmark(payload: unknown): BenchmarkDetail {
  const value = strictRecord(payload, [
    'summary',
    'tool_selection',
    'retrieval',
    'agent',
    'rule_compliance',
    'failed_cases',
    'limitations',
  ])
  return {
    summary: parseBenchmarkSummary(value.summary),
    tool_selection: nullable(value.tool_selection, parseToolSelection),
    retrieval: nullable(value.retrieval, parseRetrieval),
    agent: nullable(value.agent, parseAgent),
    rule_compliance: nullable(value.rule_compliance, parseRuleCompliance),
    failed_cases: arrayValue(value.failed_cases, parseFailureCase),
    limitations: arrayValue(value.limitations, stringOnly, 20),
  }
}

function parseBenchmarkSummary(payload: unknown): BenchmarkSummary {
  const value = strictRecord(payload, [
    'run_id',
    'run_kind',
    'dataset_name',
    'dataset_version',
    'git_commit',
    'artifact_generated_at',
    'dataset_cases',
    'observed_cases',
    'case_coverage',
    'complete_run',
  ])
  return {
    run_id: stringValue(value.run_id, 1, 64),
    run_kind: enumValue(value.run_kind, BENCHMARK_RUN_KINDS),
    dataset_name: stringValue(value.dataset_name, 1, 128),
    dataset_version: stringValue(value.dataset_version, 1, 64),
    git_commit: stringValue(value.git_commit, 1, 64),
    artifact_generated_at: datetimeValue(value.artifact_generated_at),
    dataset_cases: integerValue(value.dataset_cases, 0, 10_000_000),
    observed_cases: integerValue(value.observed_cases, 0, 10_000_000),
    case_coverage: numberValue(value.case_coverage, 0, 1),
    complete_run: booleanValue(value.complete_run),
  }
}

function parseToolSelection(payload: unknown): BenchmarkToolSelectionMetrics {
  const value = strictRecord(payload, [
    'macro_precision',
    'macro_recall',
    'macro_f1',
    'exact_match_rate',
    'permission_violation_rate',
    'duplicate_call_rate',
  ])
  return {
    macro_precision: nullableRate(value.macro_precision),
    macro_recall: nullableRate(value.macro_recall),
    macro_f1: nullableRate(value.macro_f1),
    exact_match_rate: nullableRate(value.exact_match_rate),
    permission_violation_rate: nullableRate(value.permission_violation_rate),
    duplicate_call_rate: nullableRate(value.duplicate_call_rate),
  }
}

function parseRetrieval(payload: unknown): BenchmarkRetrievalMetrics {
  const value = strictRecord(payload, [
    'status',
    'reason',
    'evaluated_cases',
    'top_k',
    'mean_recall_at_k',
    'mean_mrr',
    'mean_context_precision_at_k',
  ])
  return {
    status: enumValue(value.status, BENCHMARK_EVALUATION_STATUSES),
    reason: nullable(value.reason, (item) => stringValue(item, 0, 128)),
    evaluated_cases: nullable(value.evaluated_cases, (item) =>
      integerValue(item, 0, 10_000_000),
    ),
    top_k: nullable(value.top_k, (item) => integerValue(item, 1, 10_000)),
    mean_recall_at_k: nullableRate(value.mean_recall_at_k),
    mean_mrr: nullableRate(value.mean_mrr),
    mean_context_precision_at_k: nullableRate(value.mean_context_precision_at_k),
  }
}

function parseAgent(payload: unknown): BenchmarkAgentMetrics {
  const value = strictRecord(payload, [
    'tool_execution_count',
    'tool_success_rate',
    'timeout_rate',
    'fallback_rate',
    'average_steps',
    'p50_latency_ms',
    'p95_latency_ms',
  ])
  return {
    tool_execution_count: nullable(value.tool_execution_count, (item) =>
      integerValue(item, 0, 10_000_000),
    ),
    tool_success_rate: nullableRate(value.tool_success_rate),
    timeout_rate: nullableRate(value.timeout_rate),
    fallback_rate: nullableRate(value.fallback_rate),
    average_steps: nullable(value.average_steps, (item) =>
      numberValue(item, 0, 1_000_000),
    ),
    p50_latency_ms: nullable(value.p50_latency_ms, (item) =>
      integerValue(item, 0, 86_400_000),
    ),
    p95_latency_ms: nullable(value.p95_latency_ms, (item) =>
      integerValue(item, 0, 86_400_000),
    ),
  }
}

function parseRuleCompliance(
  payload: unknown,
): BenchmarkRuleComplianceMetrics {
  const value = strictRecord(payload, [
    'pass_rate',
    'mean_required_term_coverage',
  ])
  return {
    pass_rate: nullableRate(value.pass_rate),
    mean_required_term_coverage: nullableRate(
      value.mean_required_term_coverage,
    ),
  }
}

function parseFailureCase(payload: unknown): BenchmarkFailureCase {
  const value = strictRecord(payload, [
    'case_id',
    'tags',
    'metric_flags',
    'failure_categories',
  ])
  return {
    case_id: stringValue(value.case_id, 1, 128),
    tags: arrayValue(value.tags, stringOnly, 20),
    metric_flags: arrayValue(
      value.metric_flags,
      (item) => enumValue(item, BENCHMARK_METRIC_FLAGS),
      20,
    ),
    failure_categories: arrayValue(
      value.failure_categories,
      (item) => enumValue(item, BENCHMARK_FAILURE_CATEGORIES),
      20,
    ),
  }
}

function parseEnvelope(value: Record<string, unknown>): DemoResponseEnvelope {
  return {
    schema_version: literalNumber(value.schema_version, 1),
    trace_id: stringValue(value.trace_id, 1, 128),
    generated_at: datetimeValue(value.generated_at),
  }
}

function parseListEnvelope(value: Record<string, unknown>) {
  return {
    ...parseEnvelope(value),
    next_cursor: nullable(value.next_cursor, (item) =>
      stringValue(item, 1, 512),
    ),
    limit: integerValue(value.limit, 1, 500),
  }
}

function strictRecord(
  value: unknown,
  keys: readonly string[],
): Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    throw new SchemaMismatchError()
  }
  const record = value as Record<string, unknown>
  const actualKeys = Object.keys(record)
  if (
    actualKeys.length !== keys.length ||
    keys.some((key) => !Object.prototype.hasOwnProperty.call(record, key))
  ) {
    throw new SchemaMismatchError()
  }
  return record
}

function arrayValue<T>(
  value: unknown,
  parser: (item: unknown) => T,
  maxItems?: number,
): T[] {
  if (!Array.isArray(value) || (maxItems !== undefined && value.length > maxItems)) {
    throw new SchemaMismatchError()
  }
  return value.map(parser)
}

function nullable<T>(
  value: unknown,
  parser: (item: unknown) => T,
): T | null {
  return value === null ? null : parser(value)
}

function nullableRate(value: unknown): number | null {
  return nullable(value, (item) => numberValue(item, 0, 1))
}

function enumValue<const T extends readonly string[]>(
  value: unknown,
  allowed: T,
): T[number] {
  if (typeof value !== 'string' || !allowed.includes(value)) {
    throw new SchemaMismatchError()
  }
  return value as T[number]
}

function stringOnly(value: unknown): string {
  if (typeof value !== 'string') throw new SchemaMismatchError()
  return value
}

function stringValue(value: unknown, min: number, max: number): string {
  const result = stringOnly(value)
  if (result.length < min || result.length > max) {
    throw new SchemaMismatchError()
  }
  return result
}

function datetimeValue(value: unknown): string {
  const result = stringValue(value, 1, 128)
  if (!Number.isFinite(Date.parse(result))) throw new SchemaMismatchError()
  return result
}

function booleanValue(value: unknown): boolean {
  if (typeof value !== 'boolean') throw new SchemaMismatchError()
  return value
}

function finiteNumberValue(value: unknown): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new SchemaMismatchError()
  }
  return value
}

function numberValue(value: unknown, min: number, max: number): number {
  const result = finiteNumberValue(value)
  if (result < min || result > max) throw new SchemaMismatchError()
  return result
}

function integerValue(value: unknown, min: number, max: number): number {
  const result = numberValue(value, min, max)
  if (!Number.isInteger(result)) throw new SchemaMismatchError()
  return result
}

function literalNumber<const T extends number>(value: unknown, literal: T): T {
  if (value !== literal) throw new SchemaMismatchError()
  return literal
}
