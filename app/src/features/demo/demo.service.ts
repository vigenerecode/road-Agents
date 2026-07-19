import { API_BASE } from '@/services/config'

import {
  parseBenchmarkDetail,
  parseBenchmarkList,
  parseCapabilities,
  parseStatus,
  parseTraceDetail,
  parseTraceList,
} from './demo.contract'
import { DemoServiceError, type DemoClientErrorCode } from './demo.errors'
import type {
  BenchmarkDetailResponse,
  BenchmarkListResponse,
  DemoCapabilitiesResponse,
  DemoListQuery,
  DemoRequestOptions,
  DemoStatusResponse,
  TraceDetailResponse,
  TraceListResponse,
} from './demo.types'

const DEMO_BASE_URL = `${API_BASE}/api/v1/demo`

const publicErrorMessages: Partial<Record<DemoClientErrorCode, string>> = {
  BAD_REQUEST: '请求参数错误。',
  VALIDATION_ERROR: '请求参数错误。',
  DEMO_INVALID_CURSOR: '分页游标格式无效。',
  DEMO_INVALID_TRACE_ID: 'Trace 编号格式无效。',
  DEMO_TRACE_NOT_FOUND: 'Trace 记录不存在。',
  DEMO_TRACE_MALFORMED: 'Trace 记录格式无效。',
  DEMO_ARTIFACT_TOO_LARGE: '演示记录文件超过大小限制。',
  DEMO_ARTIFACT_UNAVAILABLE: '演示记录暂不可用。',
  DEMO_INVALID_BENCHMARK_ID: 'Benchmark 编号格式无效。',
  DEMO_BENCHMARK_NOT_FOUND: 'Benchmark 记录不存在。',
  DEMO_BENCHMARK_MALFORMED: 'Benchmark 记录格式无效。',
}

export function getDemoCapabilities(
  options: DemoRequestOptions = {},
): Promise<DemoCapabilitiesResponse> {
  return requestDemo('/capabilities', parseCapabilities, options)
}

export function getDemoStatus(
  options: DemoRequestOptions = {},
): Promise<DemoStatusResponse> {
  return requestDemo('/status', parseStatus, options)
}

export function listTraces(
  query: DemoListQuery = {},
  options: DemoRequestOptions = {},
): Promise<TraceListResponse> {
  return requestDemo(`/traces${encodeQuery(query)}`, parseTraceList, options)
}

export function getTrace(
  traceId: string,
  options: DemoRequestOptions = {},
): Promise<TraceDetailResponse> {
  return requestDemo(
    `/traces/${encodeURIComponent(traceId)}`,
    parseTraceDetail,
    options,
  )
}

export function listBenchmarks(
  query: DemoListQuery = {},
  options: DemoRequestOptions = {},
): Promise<BenchmarkListResponse> {
  return requestDemo(
    `/benchmarks${encodeQuery(query)}`,
    parseBenchmarkList,
    options,
  )
}

export function getBenchmark(
  runId: string,
  options: DemoRequestOptions = {},
): Promise<BenchmarkDetailResponse> {
  return requestDemo(
    `/benchmarks/${encodeURIComponent(runId)}`,
    parseBenchmarkDetail,
    options,
  )
}

async function requestDemo<T>(
  path: string,
  parser: (payload: unknown) => T,
  options: DemoRequestOptions,
): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${DEMO_BASE_URL}${path}`, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      cache: 'no-store',
      signal: options.signal,
    })
  } catch (error) {
    throw transportError(error)
  }
  const headerTraceId = safeTraceId(response.headers.get('X-Trace-ID'))

  let payload: unknown
  try {
    payload = await response.json()
  } catch (error) {
    if (isAbortError(error)) {
      throw new DemoServiceError(
        'DEMO_REQUEST_ABORTED',
        '已停止加载演示数据。',
        { traceId: headerTraceId, status: response.status },
      )
    }
    throw new DemoServiceError(
      'DEMO_MALFORMED_RESPONSE',
      '演示服务响应格式无效。',
      { status: response.status, traceId: headerTraceId },
    )
  }

  if (!response.ok) {
    throw mapHttpError(response.status, payload, headerTraceId)
  }

  try {
    return parser(payload)
  } catch {
    throw new DemoServiceError(
      'DEMO_SCHEMA_MISMATCH',
      '演示服务返回了无法识别的数据。',
      { status: response.status, traceId: headerTraceId },
    )
  }
}

function encodeQuery(query: DemoListQuery): string {
  const parameters = new URLSearchParams()
  if (query.limit !== undefined) parameters.set('limit', String(query.limit))
  if (query.cursor !== undefined) parameters.set('cursor', query.cursor)
  const encoded = parameters.toString()
  return encoded ? `?${encoded}` : ''
}

function transportError(error: unknown): DemoServiceError {
  if (isAbortError(error)) {
    return new DemoServiceError(
      'DEMO_REQUEST_ABORTED',
      '已停止加载演示数据。',
    )
  }
  return new DemoServiceError(
    'DEMO_NETWORK_ERROR',
    '无法连接演示服务，请检查网络后重试。',
  )
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (error instanceof Error && error.name === 'AbortError')
  )
}

function mapHttpError(
  status: number,
  payload: unknown,
  headerTraceId?: string,
): DemoServiceError {
  const parsed = parseErrorPayload(payload)
  const traceId = parsed?.traceId ?? headerTraceId
  if (status === 404 && parsed?.code === 'NOT_FOUND') {
    return new DemoServiceError(
      'DEMO_DISABLED',
      '演示控制台后端能力未启用。',
      { status, traceId },
    )
  }
  if (parsed && isPublicErrorCode(parsed.code)) {
    return new DemoServiceError(parsed.code, publicErrorMessages[parsed.code]!, {
      status,
      traceId,
    })
  }
  return new DemoServiceError(
    'DEMO_REQUEST_FAILED',
    '演示服务暂时无法完成请求。',
    { status, traceId },
  )
}

function safeTraceId(value: string | null): string | undefined {
  return value !== null && value.length >= 1 && value.length <= 128
    ? value
    : undefined
}

function parseErrorPayload(
  payload: unknown,
): { code: string; traceId: string } | null {
  if (!isRecord(payload) || !hasExactKeys(payload, ['code', 'message', 'trace_id'])) {
    return null
  }
  if (
    typeof payload.code !== 'string' ||
    typeof payload.message !== 'string' ||
    typeof payload.trace_id !== 'string' ||
    payload.code.length < 1 ||
    payload.code.length > 80 ||
    payload.message.length < 1 ||
    payload.message.length > 300 ||
    payload.trace_id.length < 1 ||
    payload.trace_id.length > 128
  ) {
    return null
  }
  return { code: payload.code, traceId: payload.trace_id }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function hasExactKeys(
  value: Record<string, unknown>,
  expected: readonly string[],
): boolean {
  const actual = Object.keys(value)
  return (
    actual.length === expected.length &&
    expected.every((key) => Object.prototype.hasOwnProperty.call(value, key))
  )
}

function isPublicErrorCode(code: string): code is DemoClientErrorCode {
  return Object.prototype.hasOwnProperty.call(publicErrorMessages, code)
}
