import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { DemoServiceError } from '@/features/demo/demo.errors'
import type { DemoStatusResponse } from '@/features/demo/demo.types'
import { DemoHealthPage } from './DemoHealthPage'

const status: DemoStatusResponse = {
  schema_version: 1,
  trace_id: 'api-trace-health',
  generated_at: '2026-07-11T10:00:00Z',
  status: 'degraded',
  dependencies: [
    { name: 'postgres', status: 'ready', ok: true, ready: null, code: null },
    {
      name: 'vector_store',
      status: 'not_ready',
      ok: true,
      ready: false,
      code: 'VECTOR_STORE_NOT_READY',
    },
  ],
}

describe('DemoHealthPage', () => {
  it('区分 API 可用与证据 readiness', async () => {
    render(<DemoHealthPage loadStatus={async () => status} />)

    expect(await screen.findByText('服务可用、证据未就绪')).toBeInTheDocument()
    expect(screen.getByText('API 可访问')).toBeInTheDocument()
    expect(screen.getByText(/API 请求编号：api-trace-health/)).toBeInTheDocument()
    expect(screen.queryByText('全部正常')).not.toBeInTheDocument()
  })

  it('依赖为空时显示空状态', async () => {
    render(
      <DemoHealthPage
        loadStatus={async () => ({ ...status, dependencies: [] })}
      />,
    )
    expect(await screen.findByText('暂无依赖状态')).toBeInTheDocument()
  })

  it('格式异常显示稳定错误状态', async () => {
    render(
      <DemoHealthPage
        loadStatus={async () => {
          throw new DemoServiceError(
            'DEMO_SCHEMA_MISMATCH',
            '演示服务返回了无法识别的数据。',
            { traceId: 'api-error-health' },
          )
        }}
      />,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('演示数据格式异常')
    expect(screen.getByText(/API 请求编号：api-error-health/)).toBeInTheDocument()
  })
})
