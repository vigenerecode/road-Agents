import { describe, expect, it, vi } from 'vitest'

import {
  checkHealth,
  streamConsultation,
} from './consultation.service'
import type {
  ConsultationStreamError,
  ConsultationStreamHandlers,
  FetchImplementation,
} from './consultation.types'

const encoder = new TextEncoder()

function streamResponse(chunks: string[]): Response {
  return new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
        controller.close()
      },
    }),
    { status: 200, headers: { 'Content-Type': 'text/event-stream' } },
  )
}

function createHandlers() {
  return {
    onToken: vi.fn<(content: string) => void>(),
    onDone: vi.fn<(sessionId: string) => void>(),
    onError: vi.fn<(error: ConsultationStreamError) => void>(),
  } satisfies ConsultationStreamHandlers
}

describe('streamConsultation', () => {
  it('posts the real backend request and dispatches token and done events', async () => {
    const handlers = createHandlers()
    const fetchImpl = vi.fn(async () =>
      streamResponse([
        'data: {"type":"token","content":"你',
        '好"}\n\ndata: {"type":"done","session_id":"session-1"}\n\n',
      ]),
    ) as unknown as FetchImplementation

    await streamConsultation(
      {
        user_id: 'anonymous-user',
        session_id: 'session-1',
        message: '头痛两天',
        patient_id: 42,
      },
      handlers,
      { fetchImpl },
    )

    expect(fetchImpl).toHaveBeenCalledTimes(1)
    expect(fetchImpl).toHaveBeenCalledWith(
      'http://localhost:8080/api/v1/chat/stream',
      expect.objectContaining({
        method: 'POST',
        headers: { Accept: 'text/event-stream', 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_id: 'anonymous-user',
          session_id: 'session-1',
          message: '头痛两天',
          patient_id: 42,
        }),
      }),
    )
    expect(handlers.onToken).toHaveBeenCalledWith('你好')
    expect(handlers.onDone).toHaveBeenCalledWith('session-1')
    expect(handlers.onError).not.toHaveBeenCalled()
  })

  it('maps a stream error to a safe local error without exposing backend text', async () => {
    const handlers = createHandlers()
    const fetchImpl = vi.fn(async () =>
      streamResponse([
        'data: {"type":"error","code":"CHAT_STREAM_ERROR","message":"Traceback at postgresql://secret","trace_id":"api-safe-id"}\n\n',
      ]),
    ) as unknown as FetchImplementation

    await streamConsultation(
      { user_id: 'u', session_id: 's', message: 'private symptom' },
      handlers,
      { fetchImpl },
    )

    const error = handlers.onError.mock.calls[0]?.[0] as ConsultationStreamError
    expect(error).toEqual({
      code: 'CHAT_STREAM_ERROR',
      message: '服务暂时无法完成本次回答，请稍后重试。',
      retryable: true,
      traceId: 'api-safe-id',
    })
    expect(JSON.stringify(error)).not.toContain('Traceback')
    expect(fetchImpl).toHaveBeenCalledTimes(1)
    expect(handlers.onDone).not.toHaveBeenCalled()
  })

  it('marks a token-only EOF as interrupted and never retries the POST', async () => {
    const handlers = createHandlers()
    const fetchImpl = vi.fn(async () =>
      streamResponse(['data: {"type":"token","content":"partial"}\n\n']),
    ) as unknown as FetchImplementation

    await streamConsultation(
      { user_id: 'u', session_id: 's', message: 'question' },
      handlers,
      { fetchImpl },
    )

    expect(handlers.onToken).toHaveBeenCalledWith('partial')
    expect(handlers.onError).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'STREAM_INTERRUPTED', retryable: true }),
    )
    expect(fetchImpl).toHaveBeenCalledTimes(1)
  })

  it('warns that a partial answer may be incomplete when stream reading fails', async () => {
    const handlers = createHandlers()
    let pullCount = 0
    const fetchImpl = vi.fn(async () =>
      new Response(
        new ReadableStream<Uint8Array>({
          pull(controller) {
            if (pullCount === 0) {
              pullCount += 1
              controller.enqueue(
                encoder.encode(
                  'data: {"type":"token","content":"partial"}\n\n',
                ),
              )
              return
            }
            controller.error(new Error('private transport detail'))
          },
        }),
        { status: 200, headers: { 'Content-Type': 'text/event-stream' } },
      ),
    ) as unknown as FetchImplementation

    await streamConsultation(
      { user_id: 'u', session_id: 's', message: 'question' },
      handlers,
      { fetchImpl },
    )

    expect(handlers.onToken).toHaveBeenCalledWith('partial')
    expect(handlers.onError).toHaveBeenCalledWith({
      code: 'STREAM_INTERRUPTED',
      message: '连接已中断，以上回答可能不完整。',
      retryable: true,
    })
    expect(JSON.stringify(handlers.onError.mock.calls)).not.toContain(
      'private transport detail',
    )
    expect(fetchImpl).toHaveBeenCalledTimes(1)
  })

  it('reports abort as a safe stopped state rather than leaking an exception', async () => {
    const handlers = createHandlers()
    const controller = new AbortController()
    const fetchImpl = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('private abort detail', 'AbortError'))
          })
        }),
    ) as unknown as FetchImplementation

    const request = streamConsultation(
      { user_id: 'u', session_id: 's', message: 'question' },
      handlers,
      { fetchImpl, signal: controller.signal },
    )
    controller.abort()
    await request

    expect(handlers.onError).toHaveBeenCalledWith({
      code: 'REQUEST_ABORTED',
      message: '已停止本次回答。',
      retryable: false,
    })
    expect(JSON.stringify(handlers.onError.mock.calls)).not.toContain(
      'private abort detail',
    )
  })

  it('maps a non-SSE HTTP failure without reading raw server details', async () => {
    const handlers = createHandlers()
    const fetchImpl = vi.fn(async () =>
      new Response('Traceback with database secret', { status: 500 }),
    ) as unknown as FetchImplementation

    await streamConsultation(
      { user_id: 'u', session_id: 's', message: 'question' },
      handlers,
      { fetchImpl },
    )

    expect(handlers.onError).toHaveBeenCalledWith({
      code: 'HTTP_500',
      message: '服务暂时不可用，请稍后重试。',
      retryable: true,
    })
    expect(fetchImpl).toHaveBeenCalledTimes(1)
  })

  it('rejects a done event for a different session', async () => {
    const handlers = createHandlers()
    const fetchImpl = vi.fn(async () =>
      streamResponse([
        'data: {"type":"done","session_id":"another-session"}\n\n',
      ]),
    ) as unknown as FetchImplementation

    await streamConsultation(
      { user_id: 'u', session_id: 'expected-session', message: 'question' },
      handlers,
      { fetchImpl },
    )

    expect(handlers.onDone).not.toHaveBeenCalled()
    expect(handlers.onError).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'SESSION_MISMATCH', retryable: false }),
    )
  })
})

describe('checkHealth', () => {
  it('checks the root health endpoint without an API version prefix', async () => {
    const fetchImpl = vi.fn(async () =>
      new Response(JSON.stringify({ status: 'ok' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ) as unknown as FetchImplementation

    await expect(checkHealth(fetchImpl)).resolves.toEqual({ status: 'ok' })
    expect(fetchImpl).toHaveBeenCalledWith(
      'http://localhost:8080/health',
      expect.objectContaining({
        headers: { Accept: 'application/json' },
        signal: expect.any(AbortSignal),
      }),
    )
  })

  it('returns unavailable for network and invalid health responses', async () => {
    const fetchImpl = vi.fn(async () => {
      throw new Error('private network detail')
    }) as unknown as FetchImplementation

    await expect(checkHealth(fetchImpl)).resolves.toEqual({
      status: 'unavailable',
    })
  })

  it('aborts a health check that exceeds its timeout', async () => {
    const fetchImpl = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('timeout detail', 'AbortError'))
          })
        }),
    ) as unknown as FetchImplementation

    await expect(checkHealth(fetchImpl, 1)).resolves.toEqual({
      status: 'unavailable',
    })
    expect(fetchImpl).toHaveBeenCalledWith(
      'http://localhost:8080/health',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
  })
})
