import { describe, expect, it } from 'vitest'

import { SseParser, SseProtocolError } from './sse-parser'

const encoder = new TextEncoder()

function bytes(value: string): Uint8Array {
  return encoder.encode(value)
}

describe('SseParser', () => {
  it('waits for a complete SSE frame when JSON and delimiters cross chunks', () => {
    const parser = new SseParser()

    expect(parser.push(bytes('data: {"type":"token","content":"你'))).toEqual([])
    expect(parser.push(bytes('好"}\n'))).toEqual([])
    expect(parser.push(bytes('\ndata: {"type":"done","session_id":"s-1"}\n\n'))).toEqual([
      { type: 'token', content: '你好' },
      { type: 'done', session_id: 's-1' },
    ])
    expect(parser.finish()).toEqual([])
  })

  it('preserves a Chinese UTF-8 character split between byte chunks', () => {
    const parser = new SseParser()
    const encoded = bytes('data: {"type":"token","content":"胸痛"}\n\n')
    const splitAt = encoded.indexOf(0xe7) + 1

    expect(parser.push(encoded.slice(0, splitAt))).toEqual([])
    expect(parser.push(encoded.slice(splitAt))).toEqual([
      { type: 'token', content: '胸痛' },
    ])
  })

  it('supports CRLF frames and multiple frames in one network chunk', () => {
    const parser = new SseParser()

    expect(
      parser.push(
        bytes(
          'data: {"type":"token","content":"A"}\r\n\r\n' +
            'data: {"type":"error","code":"CHAT_STREAM_ERROR","message":"服务器内部错误","trace_id":"api-1"}\r\n\r\n',
        ),
      ),
    ).toEqual([
      { type: 'token', content: 'A' },
      {
        type: 'error',
        code: 'CHAT_STREAM_ERROR',
        message: '服务器内部错误',
        trace_id: 'api-1',
      },
    ])
  })

  it('accepts data fields without a space and ignores SSE comments', () => {
    const parser = new SseParser()

    expect(
      parser.push(
        bytes(': keepalive\ndata:{"type":"token","content":"answer"}\n\n'),
      ),
    ).toEqual([{ type: 'token', content: 'answer' }])
  })

  it('returns a non-sensitive unknown event without retaining its payload', () => {
    const parser = new SseParser()

    expect(
      parser.push(
        bytes(
          'data: {"type":"future.event","medical_text":"private symptom"}\n\n',
        ),
      ),
    ).toEqual([{ type: 'unknown', eventType: 'future.event' }])
  })

  it('throws a safe protocol error for malformed JSON', () => {
    const parser = new SseParser()

    expect(() =>
      parser.push(bytes('data: {"private":"patient symptom"\n\n')),
    ).toThrowError(SseProtocolError)

    try {
      parser.push(bytes('data: definitely-private\n\n'))
    } catch (error) {
      expect(String(error)).not.toContain('definitely-private')
    }
  })

  it('rejects an unterminated frame when the connection ends', () => {
    const parser = new SseParser()
    parser.push(bytes('data: {"type":"token","content":"partial"}'))

    expect(() => parser.finish()).toThrowError(
      expect.objectContaining({ code: 'STREAM_INTERRUPTED' }),
    )
  })

  it('rejects known events whose fields do not match the backend contract', () => {
    const parser = new SseParser()

    expect(() =>
      parser.push(bytes('data: {"type":"token","content":42}\n\n')),
    ).toThrowError(expect.objectContaining({ code: 'INVALID_STREAM_EVENT' }))
  })
})
