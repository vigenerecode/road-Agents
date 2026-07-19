import { describe, expect, it } from 'vitest'

import { createSessionId, getAnonymousUserId } from './ids'

class MemoryStorage implements Pick<Storage, 'getItem' | 'setItem'> {
  private readonly values = new Map<string, string>()

  getItem(key: string): string | null {
    return this.values.get(key) ?? null
  }

  setItem(key: string, value: string): void {
    this.values.set(key, value)
  }
}

class ThrowingStorage implements Pick<Storage, 'getItem' | 'setItem'> {
  getItem(): string | null {
    throw new DOMException('storage blocked', 'SecurityError')
  }

  setItem(): void {
    throw new DOMException('storage blocked', 'SecurityError')
  }
}

describe('getAnonymousUserId', () => {
  it('creates an anonymous id once and restores it from the provided storage', () => {
    const storage = new MemoryStorage()

    const first = getAnonymousUserId(storage)
    const restored = getAnonymousUserId(storage)

    expect(first).toMatch(/^anonymous-[0-9a-f-]{36}$/)
    expect(restored).toBe(first)
  })

  it('replaces an invalid stored id instead of sending it to the medical API', () => {
    const storage = new MemoryStorage()
    storage.setItem('gongda-medical-anonymous-user-id', 'patient free text')

    const id = getAnonymousUserId(storage)

    expect(id).toMatch(/^anonymous-[0-9a-f-]{36}$/)
    expect(id).not.toContain('patient free text')
  })

  it('falls back to an in-memory id when browser storage is blocked', () => {
    expect(getAnonymousUserId(new ThrowingStorage())).toMatch(
      /^anonymous-[0-9a-f-]{36}$/,
    )
  })
})

describe('createSessionId', () => {
  it('creates a route-safe unique consultation session id', () => {
    const first = createSessionId()
    const second = createSessionId()

    expect(first).toMatch(/^consultation-[0-9a-f-]{36}$/)
    expect(second).not.toBe(first)
  })
})
