import { afterEach, describe, expect, it, vi } from 'vitest'

import { copyText } from './copyText'

afterEach(() => {
  vi.useRealTimers()
})

describe('copyText', () => {
  it('Clipboard API 成功时不调用 fallback', async () => {
    const clipboardWrite = vi.fn(async () => undefined)
    const legacyCopy = vi.fn(() => true)

    await copyText('trace-1', { clipboardWrite, legacyCopy })

    expect(clipboardWrite).toHaveBeenCalledWith('trace-1')
    expect(legacyCopy).not.toHaveBeenCalled()
  })

  it('Clipboard API 悬挂超时后使用 fallback', async () => {
    vi.useFakeTimers()
    const clipboardWrite = vi.fn(() => new Promise<void>(() => undefined))
    const legacyCopy = vi.fn(() => true)

    const copying = copyText('trace-2', {
      clipboardWrite,
      legacyCopy,
      timeoutMs: 100,
    })
    await vi.advanceTimersByTimeAsync(100)
    await copying

    expect(legacyCopy).toHaveBeenCalledWith('trace-2')
  })

  it('两种复制方式都失败时返回安全失败', async () => {
    const clipboardWrite = vi.fn(async () => {
      throw new Error('permission denied')
    })

    await expect(
      copyText('trace-3', { clipboardWrite, legacyCopy: () => false }),
    ).rejects.toThrow('无法复制 Trace ID')
  })
})
