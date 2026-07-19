import type { ConsultationWireEvent } from './consultation.types'

export class SseProtocolError extends Error {
  readonly code: string

  constructor(code: string) {
    super('流式响应格式无效')
    this.name = 'SseProtocolError'
    this.code = code
  }
}

export class SseParser {
  private readonly decoder = new TextDecoder()
  private buffer = ''

  push(chunk: Uint8Array): ConsultationWireEvent[] {
    this.buffer += this.decoder.decode(chunk, { stream: true })
    return this.readCompleteFrames()
  }

  finish(): ConsultationWireEvent[] {
    this.buffer += this.decoder.decode()
    const events = this.readCompleteFrames()
    if (this.buffer.trim()) {
      this.buffer = ''
      throw new SseProtocolError('STREAM_INTERRUPTED')
    }
    return events
  }

  private readCompleteFrames(): ConsultationWireEvent[] {
    const events: ConsultationWireEvent[] = []

    while (true) {
      const boundary = findFrameBoundary(this.buffer)
      if (!boundary) break

      const frame = this.buffer.slice(0, boundary.index)
      this.buffer = this.buffer.slice(boundary.index + boundary.length)
      const event = parseFrame(frame)
      if (event) events.push(event)
    }

    return events
  }
}

function findFrameBoundary(
  value: string,
): { index: number; length: number } | undefined {
  const lfIndex = value.indexOf('\n\n')
  const crlfIndex = value.indexOf('\r\n\r\n')

  if (lfIndex < 0 && crlfIndex < 0) return undefined
  if (crlfIndex >= 0 && (lfIndex < 0 || crlfIndex < lfIndex)) {
    return { index: crlfIndex, length: 4 }
  }
  return { index: lfIndex, length: 2 }
}

function parseFrame(frame: string): ConsultationWireEvent | undefined {
  const data = frame
    .split(/\r?\n/)
    .filter((line) => line.startsWith('data:'))
    .map((line) => {
      const value = line.slice(5)
      return value.startsWith(' ') ? value.slice(1) : value
    })
    .join('\n')

  if (!data) return undefined

  let parsed: unknown
  try {
    parsed = JSON.parse(data)
  } catch {
    throw new SseProtocolError('INVALID_SSE_JSON')
  }

  if (!isRecord(parsed) || typeof parsed.type !== 'string') {
    throw new SseProtocolError('INVALID_STREAM_EVENT')
  }

  switch (parsed.type) {
    case 'token':
      if (typeof parsed.content !== 'string') {
        throw new SseProtocolError('INVALID_STREAM_EVENT')
      }
      return { type: 'token', content: parsed.content }
    case 'done':
      if (typeof parsed.session_id !== 'string') {
        throw new SseProtocolError('INVALID_STREAM_EVENT')
      }
      return { type: 'done', session_id: parsed.session_id }
    case 'error':
      if (
        typeof parsed.code !== 'string' ||
        typeof parsed.message !== 'string' ||
        typeof parsed.trace_id !== 'string'
      ) {
        throw new SseProtocolError('INVALID_STREAM_EVENT')
      }
      return {
        type: 'error',
        code: parsed.code,
        message: parsed.message,
        trace_id: parsed.trace_id,
      }
    default:
      return { type: 'unknown', eventType: parsed.type }
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
