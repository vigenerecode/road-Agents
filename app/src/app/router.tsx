import type { ComponentType } from 'react'
import {
  createBrowserRouter,
  Link,
  type LazyRouteFunction,
  type RouteObject,
} from 'react-router-dom'

import { ConsultationPage } from '@/pages/patient/ConsultationPage'

import { DemoHydrateFallback } from './DemoHydrateFallback'

type DemoLayoutModule = {
  Component: ComponentType
}

type AppRouteOptions = {
  demoFlag?: string
  loadDemoLayout?: () => Promise<DemoLayoutModule>
}

const defaultDemoLayoutLoader = async (): Promise<DemoLayoutModule> => {
  const module = await import('@/layouts/DemoLayout')
  return { Component: module.DemoLayout }
}

export function isDemoUiEnabled(value: string | undefined): boolean {
  return value === 'true'
}

export function createAppRoutes({
  demoFlag,
  loadDemoLayout = defaultDemoLayoutLoader,
}: AppRouteOptions = {}): RouteObject[] {
  const routes: RouteObject[] = [
    { path: '/', element: <ConsultationPage /> },
  ]
  if (isDemoUiEnabled(demoFlag)) {
    routes.push({
      path: '/demo',
      lazy: loadDemoLayout as LazyRouteFunction<RouteObject>,
      HydrateFallback: DemoHydrateFallback,
      children: [
        {
          index: true,
          lazy: async () => {
            const module = await import('@/pages/demo/DemoOverviewPage')
            return { Component: module.DemoOverviewPage }
          },
        },
        {
          path: 'live',
          lazy: async () => {
            const module = await import('@/pages/demo/LiveDemoPage')
            return { Component: module.LiveDemoPage }
          },
        },
        {
          path: 'health',
          lazy: async () => {
            const module = await import('@/pages/demo/DemoHealthPage')
            return { Component: module.DemoHealthPage }
          },
        },
        {
          path: 'traces',
          lazy: async () => {
            const module = await import('@/pages/demo/TraceListPage')
            return { Component: module.TraceListPage }
          },
        },
        {
          path: 'traces/:traceId',
          lazy: async () => {
            const module = await import('@/pages/demo/TraceDetailPage')
            return { Component: module.TraceDetailPage }
          },
        },
        {
          path: 'benchmarks',
          lazy: async () => {
            const module = await import('@/pages/demo/BenchmarkListPage')
            return { Component: module.BenchmarkListPage }
          },
        },
        {
          path: 'benchmarks/:runId',
          lazy: async () => {
            const module = await import('@/pages/demo/BenchmarkDetailPage')
            return { Component: module.BenchmarkDetailPage }
          },
        },
        {
          path: '*',
          element: (
            <section className="demo-page demo-state" role="alert">
              <h1>演示页面不存在</h1>
              <p>该演示页面不存在或已移动。</p>
              <Link className="demo-action" to="/demo">返回演示总览</Link>
            </section>
          ),
        },
      ],
    })
  }
  routes.push({
    path: '*',
    element: (
      <main>
        <h1>页面不存在</h1>
        <p>你访问的页面不存在或已移动。</p>
        <Link to="/">返回患者问诊</Link>
      </main>
    ),
  })
  return routes
}

export const appRouter = createBrowserRouter(
  createAppRoutes({ demoFlag: import.meta.env.VITE_ENABLE_DEMO_UI }),
)
