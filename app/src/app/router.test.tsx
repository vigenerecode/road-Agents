import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { createAppRoutes, isDemoUiEnabled } from './router'

function renderRoute(
  initialEntry: string,
  options: Parameters<typeof createAppRoutes>[0],
) {
  const router = createMemoryRouter(createAppRoutes(options), {
    initialEntries: [initialEntry],
  })
  return render(<RouterProvider router={router} />)
}

describe('app router', () => {
  it('保留患者首页且不会加载 Demo 布局', async () => {
    const loadDemoLayout = vi.fn()

    renderRoute('/', { demoFlag: 'true', loadDemoLayout })

    expect(
      await screen.findByRole('heading', {
        name: '工大医疗智能问诊',
        level: 1,
      }),
    ).toBeInTheDocument()
    expect(screen.queryByText('Agent管理')).not.toBeInTheDocument()
    expect(loadDemoLayout).not.toHaveBeenCalled()
  })

  it.each([undefined, 'false', 'TRUE', '1', ' true '])(
    '仅在值精确等于 true 时开启 Demo：%s',
    (demoFlag) => {
      expect(isDemoUiEnabled(demoFlag)).toBe(false)
    },
  )

  it('值精确等于 true 时开启 Demo', () => {
    expect(isDemoUiEnabled('true')).toBe(true)
  })

  it('Demo lazy 路由提供初始 hydration 加载兜底', () => {
    const demoRoute = createAppRoutes({ demoFlag: 'true' }).find(
      (route) => route.path === '/demo',
    )

    expect(demoRoute?.HydrateFallback).toBeTypeOf('function')
  })

  it.each(['/demo', '/demo/traces/example-trace'])(
    '关闭时不注册 Demo 路由并由全局 404 处理：%s',
    async (path) => {
      const loadDemoLayout = vi.fn()

      renderRoute(path, { demoFlag: 'false', loadDemoLayout })

      expect(
        await screen.findByRole('heading', { name: '页面不存在' }),
      ).toBeInTheDocument()
      expect(screen.queryByText('演示控制台未开放')).not.toBeInTheDocument()
      expect(loadDemoLayout).not.toHaveBeenCalled()
    },
  )

  it('开启时懒加载独立 Demo 布局', async () => {
    const loadDemoLayout = vi.fn(async () => ({
      Component: () => <h1>测试 Demo 布局</h1>,
    }))

    renderRoute('/demo', { demoFlag: 'true', loadDemoLayout })

    expect(
      await screen.findByRole('heading', { name: '测试 Demo 布局' }),
    ).toBeInTheDocument()
    expect(loadDemoLayout).toHaveBeenCalledTimes(1)
  })

  it('开启时 Demo 深链同样由懒加载布局接管', async () => {
    const loadDemoLayout = vi.fn(async () => ({
      Component: () => <h1>深链 Demo 布局</h1>,
    }))

    renderRoute('/demo/traces/example-trace', {
      demoFlag: 'true',
      loadDemoLayout,
    })

    expect(
      await screen.findByRole('heading', { name: '深链 Demo 布局' }),
    ).toBeInTheDocument()
    expect(loadDemoLayout).toHaveBeenCalledTimes(1)
  })

  it('默认路由为 Demo Live 深链懒加载真实页面', async () => {
    renderRoute('/demo/live', { demoFlag: 'true' })

    expect(await screen.findByText('工大医疗 Agent 工程演示台')).toBeInTheDocument()
    expect(
      await screen.findByRole('heading', {
        name: 'Live Demo 安全门禁',
        level: 1,
      }),
    ).toBeInTheDocument()
    expect(screen.getByText('未开放（not_exposed）')).toBeInTheDocument()
  })

  it('Demo 内未知深链显示控制台内 404', async () => {
    renderRoute('/demo/not-a-real-page', { demoFlag: 'true' })

    expect(
      await screen.findByRole('heading', { name: '演示页面不存在' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '返回演示总览' })).toHaveAttribute(
      'href',
      '/demo',
    )
  })

  it('未知地址显示独立 404，不回退到患者页', async () => {
    renderRoute('/definitely-unknown', { demoFlag: 'false' })

    expect(
      await screen.findByRole('heading', { name: '页面不存在' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: '工大医疗智能问诊' }),
    ).not.toBeInTheDocument()
  })
})
