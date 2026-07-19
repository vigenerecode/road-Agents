export interface ConsultationRequest {
  user_id: string
  session_id: string
  message: string
  patient_id?: number | null
}

export type ConsultationWireEvent =
  | { type: 'token'; content: string }
  | { type: 'done'; session_id: string }
  | {
      type: 'error'
      code: string
      message: string
      trace_id: string
    }
  | { type: 'unknown'; eventType: string }

export interface ConsultationStreamError {
  code: string
  message: string
  retryable: boolean
  traceId?: string
}

export interface ConsultationStreamHandlers {
  onToken(content: string): void
  onDone(sessionId: string): void
  onError(error: ConsultationStreamError): void
}

export type FetchImplementation = typeof fetch

export interface ConsultationStreamOptions {
  signal?: AbortSignal
  fetchImpl?: FetchImplementation
}

export interface HealthStatus {
  status: 'ok' | 'unavailable'
}
