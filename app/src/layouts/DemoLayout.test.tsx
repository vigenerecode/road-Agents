import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { DemoLayout } from './DemoLayout'

function renderLayout() {
  return render(
    <MemoryRouter initialEntries={['/demo']}>
      <Routes>
        <Route path="/demo" element={<DemoLayout />}>
          <Route index element={<h2>总览内容</h2>} />
          <Route path="health" element={<h2>健康内容</h2>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

describe('DemoLayout', () => {
  it('提供跳转主内容、独立导航和 Outlet 内容区', () => {
    renderLayout()

    expect(screen.getByRole('link', { name: '跳到主内容' })).toHaveAttribute(
      'href',
      '#demo-main',
    )
    expect(screen.getByRole('banner')).toHaveTextContent(
      '开发 / 面试演示，非患者服务',
    )
    expect(
      screen.queryByRole('heading', {
        name: '工大医疗 Agent 工程演示台',
      }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: '演示台导航' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '总览' })).toHaveAttribute(
      'href',
      '/demo',
    )
    expect(screen.getByRole('link', { name: '运行健康' })).toHaveAttribute(
      'href',
      '/demo/health',
    )
    expect(screen.getByRole('link', { name: 'Agent Trace' })).toHaveAttribute(
      'href',
      '/demo/traces',
    )
    expect(screen.getByRole('link', { name: 'Benchmark' })).toHaveAttribute(
      'href',
      '/demo/benchmarks',
    )
    expect(screen.getByRole('link', { name: 'Live 门禁' })).toHaveAttribute(
      'href',
      '/demo/live',
    )
    expect(screen.getByRole('main')).toHaveAttribute('id', 'demo-main')
    expect(screen.getByRole('heading', { name: '总览内容' })).toBeInTheDocument()
  })

  it('移动导航接管焦点并可用 Escape 关闭后返回触发按钮', async () => {
    const user = userEvent.setup()
    renderLayout()

    const trigger = screen.getByRole('button', { name: '打开导航' })
    await user.click(trigger)

    const close = screen.getByRole('button', { name: '关闭导航' })
    expect(close).toHaveFocus()
    await user.keyboard('{Escape}')

    expect(trigger).toHaveFocus()

    await user.click(trigger)
    const closeAgain = screen.getByRole('button', { name: '关闭导航' })
    expect(closeAgain).toHaveFocus()
    await user.keyboard('{Shift>}{Tab}{/Shift}')
    expect(screen.getByRole('link', { name: 'Live 门禁' })).toHaveFocus()

    await user.click(screen.getByRole('link', { name: '运行健康' }))
    expect(trigger).toHaveFocus()
  })
})
