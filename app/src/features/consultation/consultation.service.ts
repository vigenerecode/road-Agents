import { API_BASE } from '@/services/config'

import { SseParser, SseProtocolError } from './sse-parser'
import type {
  ConsultationRequest,
  ConsultationStreamError,
  ConsultationStreamHandlers,
  ConsultationStreamOptions,
  FetchImplementation,
  HealthStatus,
} from './consultation.types'

const CHAT_STREAM_URL = `${API_BASE}/api/v1/chat/stream`
const HEALTH_URL = `${API_BASE}/health`

export type StreamConsultation = typeof streamConsultation
export type HealthCheck = typeof checkHealth

export async function streamConsultation(
  request: ConsultationRequest,
  handlers: ConsultationStreamHandlers,
  options: ConsultationStreamOptions = {},
): Promise<void> {
  const fetchImpl = options.fetchImpl ?? fetch
  let terminalEventReceived = false
  let tokenReceived = false

  try {
    const response = await fetchImpl(CHAT_STREAM_URL, {
      method: 'POST',
      headers: {
        Accept: 'text/event-stream',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(request),
      signal: options.signal,
    })

    if (!response.ok || !response.body) {
      handlers.onError(httpError(response.status))
      return
    }

    const parser = new SseParser()
    const reader = response.body.getReader()

    try {
      while (!terminalEventReceived) {
        const { done, value } = await reader.read()
        if (done) break

        for (const event of parser.push(value)) {
          if (terminalEventReceived) break

          if (event.type === 'token') {
            tokenReceived = true
            handlers.onToken(event.content)
          } else if (event.type === 'done') {
            terminalEventReceived = true
            if (event.session_id !== request.session_id) {
              handlers.onError({
                code: 'SESSION_MISMATCH',
                message: '会话状态异常，请重新开始问诊。',
                retryable: false,
              })
            } else {
              handlers.onDone(event.session_id)
            }
          } else if (event.type === 'error') {
            terminalEventReceived = true
            handlers.onError({
              code: event.code,
              message: '服务暂时无法完成本次回答，请稍后重试。',
              retryable: true,
              traceId: event.trace_id,
            })
          }
        }
      }

      if (!terminalEventReceived) {
        parser.finish()
        handlers.onError({
          code: 'STREAM_INTERRUPTED',
          message: tokenReceived
            ? '连接已中断，以上回答可能不完整。'
            : '连接已中断，请稍后重试。',
          retryable: true,
        })
      }
    } finally {
      reader.releaseLock()
    }
  } catch (error) {
    handlers.onError(mapTransportError(error, tokenReceived))
  }
}

export async function checkHealth(
  fetchImpl: FetchImplementation = fetch,
  timeoutMs = 3000,
): Promise<HealthStatus> {
  const controller = new AbortController()
  const timeoutId = globalThis.setTimeout(() => controller.abort(), timeoutMs)

  try {
    const response = await fetchImpl(HEALTH_URL, {
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    })
    if (!response.ok) return { status: 'unavailable' }

    const payload: unknown = await response.json()
    if (
      typeof payload === 'object' &&
      payload !== null &&
      'status' in payload &&
      payload.status === 'ok'
    ) {
      return { status: 'ok' }
    }
  } catch {
    // Health failures are represented as a capability state, not logged.
  } finally {
    globalThis.clearTimeout(timeoutId)
  }

  return { status: 'unavailable' }
}

function httpError(status: number): ConsultationStreamError {
  if (status === 422) {
    return {
      code: 'HTTP_422',
      message: '请求信息不完整，请检查后重试。',
      retryable: false,
    }
  }

  return {
    code: `HTTP_${status || 'NETWORK'}`,
    message: '服务暂时不可用，请稍后重试。',
    retryable: status === 0 || status === 429 || status >= 500,
  }
}

function mapTransportError(
  error: unknown,
  tokenReceived: boolean,
): ConsultationStreamError {
  if (error instanceof DOMException && error.name === 'AbortError') {
    return {
      code: 'REQUEST_ABORTED',
      message: '已停止本次回答。',
      retryable: false,
    }
  }

  if (tokenReceived) {
    return {
      code: 'STREAM_INTERRUPTED',
      message: '连接已中断，以上回答可能不完整。',
      retryable: true,
    }
  }

  if (error instanceof SseProtocolError) {
    return {
      code: error.code,
      message:
        error.code === 'STREAM_INTERRUPTED'
          ? '连接已中断，以上回答可能不完整。'
          : '收到的回答格式异常，请稍后重试。',
      retryable: true,
    }
  }

  return {
    code: 'NETWORK_UNAVAILABLE',
    message: '无法连接问诊服务，请检查网络后重试。',
    retryable: true,
  }
}
