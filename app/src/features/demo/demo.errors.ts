export type DemoClientErrorCode =
  | 'DEMO_DISABLED'
  | 'DEMO_NETWORK_ERROR'
  | 'DEMO_REQUEST_ABORTED'
  | 'DEMO_MALFORMED_RESPONSE'
  | 'DEMO_SCHEMA_MISMATCH'
  | 'DEMO_REQUEST_FAILED'
  | 'BAD_REQUEST'
  | 'VALIDATION_ERROR'
  | 'DEMO_INVALID_CURSOR'
  | 'DEMO_INVALID_TRACE_ID'
  | 'DEMO_TRACE_NOT_FOUND'
  | 'DEMO_TRACE_MALFORMED'
  | 'DEMO_ARTIFACT_TOO_LARGE'
  | 'DEMO_ARTIFACT_UNAVAILABLE'
  | 'DEMO_INVALID_BENCHMARK_ID'
  | 'DEMO_BENCHMARK_NOT_FOUND'
  | 'DEMO_BENCHMARK_MALFORMED'

export class DemoServiceError extends Error {
  readonly code: DemoClientErrorCode
  readonly traceId?: string
  readonly status?: number

  constructor(
    code: DemoClientErrorCode,
    message: string,
    options: { traceId?: string; status?: number } = {},
  ) {
    super(message)
    this.name = 'DemoServiceError'
    this.code = code
    this.traceId = options.traceId
    this.status = options.status
  }
}
