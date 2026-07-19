import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { LiveDemoPage } from './LiveDemoPage'

describe('LiveDemoPage', () => {
  it('固定为 not_exposed，且没有身份或医疗文本输入', () => {
    render(
      <MemoryRouter>
        <LiveDemoPage />
      </MemoryRouter>,
    )

    expect(screen.getByText('未开放（not_exposed）')).toBeInTheDocument()
    expect(screen.getByText(/开发身份不等于认证/)).toBeInTheDocument()
    expect(screen.getByText(/不要输入真实患者信息/)).toBeInTheDocument()
    expect(screen.getByText(/API Trace 与 Agent Trace 尚未安全关联/)).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.queryByLabelText(/user_id|patient_id/i)).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '返回患者问诊' })).toHaveAttribute('href', '/')
  })

  it('渲染时不发送请求、不访问 Storage、不写 console', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const localStorageSpy = vi.spyOn(Storage.prototype, 'getItem')
    const sessionStorageSpy = vi.spyOn(Storage.prototype, 'setItem')
    const consoleSpy = vi.spyOn(console, 'log').mockImplementation(() => undefined)

    try {
      render(
        <MemoryRouter>
          <LiveDemoPage />
        </MemoryRouter>,
      )
      expect(fetchSpy).not.toHaveBeenCalled()
      expect(localStorageSpy).not.toHaveBeenCalled()
      expect(sessionStorageSpy).not.toHaveBeenCalled()
      expect(consoleSpy).not.toHaveBeenCalled()
    } finally {
      fetchSpy.mockRestore()
      localStorageSpy.mockRestore()
      sessionStorageSpy.mockRestore()
      consoleSpy.mockRestore()
    }
  })
})
