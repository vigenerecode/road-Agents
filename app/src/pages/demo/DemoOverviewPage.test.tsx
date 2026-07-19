import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { DemoServiceError } from '@/features/demo/demo.errors'
import type {
  DemoCapabilitiesResponse,
  DemoStatusResponse,
  TraceListResponse,
  BenchmarkListResponse,
} from '@/features/demo/demo.types'
import { DemoOverviewPage } from './DemoOverviewPage'

const envelope = {
  schema_version: 1 as const,
  trace_id: 'api-trace-1',
  generated_at: '2026-07-11T10:00:00Z',
}

const capabilities: DemoCapabilitiesResponse = {
  ...envelope,
  capabilities: [
    {
      key: 'health',
      status: 'available',
      label: '健康检查',
      description: '基础 API 健康状态。',
    },
    {
      key: 'safe_live_demo',
      status: 'not_exposed',
      label: '安全实时演示',
      description: '当前没有安全匿名隔离契约。',
    },
  ],
}

const status: DemoStatusResponse = {
  ...envelope,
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

const traces: TraceListResponse = {
  ...envelope,
  limit: 5,
  next_cursor: null,
  items: [],
}

const benchmarks: BenchmarkListResponse = {
  ...envelope,
  limit: 5,
  next_cursor: null,
  items: [],
}

const populatedTraces: TraceListResponse = {
  ...traces,
  items: [
    {
      trace_id: 'trace-overview-1',
      started_at: '2026-07-11T09:30:00Z',
      status: 'ok',
      step_count: 3,
      total_latency_ms: 321,
      tool_call_count: 1,
      fallback_count: 1,
      evidence_count: 4,
    },
  ],
}

const liveBenchmarks: BenchmarkListResponse = {
  ...benchmarks,
  items: [
    {
      run_id: 'live-run-1',
      run_kind: 'live',
      dataset_name: 'knowledge-live',
      dataset_version: '2026-07',
      git_commit: 'abc1234',
      artifact_generated_at: '2026-07-11T09:45:00Z',
      dataset_cases: 12,
      observed_cases: 12,
      case_coverage: 1,
      complete_run: true,
    },
  ],
}

describe('DemoOverviewPage', () => {
  it('先展示可感知的加载状态，再展示降级与证据未就绪语义', async () => {
    let resolveStatus!: (value: DemoStatusResponse) => void
    const loadStatus = vi.fn(
      () => new Promise<DemoStatusResponse>((resolve) => (resolveStatus = resolve)),
    )

    render(
      <DemoOverviewPage
        loadCapabilities={async () => capabilities}
        loadStatus={loadStatus}
        loadTraces={async () => traces}
        loadBenchmarks={async () => benchmarks}
      />,
      { wrapper: MemoryRouter },
    )

    expect(screen.getByRole('status')).toHaveTextContent('正在加载演示总览')
    resolveStatus(status)

    expect(await screen.findByText('服务可用、证据未就绪')).toBeInTheDocument()
    expect(screen.getByText(/API online：可访问/)).toBeInTheDocument()
    expect(screen.getByText('当前为降级状态')).toBeInTheDocument()
    expect(screen.getByText('暂无最近 Trace')).toBeInTheDocument()
    expect(screen.getByText('暂无最近 Benchmark')).toBeInTheDocument()
  })

  it('只有 live Benchmark 时标为 LIVE，并展示最近记录的关键字段', async () => {
    const loadBenchmarks = vi.fn(async () => liveBenchmarks)
    render(
      <DemoOverviewPage
        loadCapabilities={async () => capabilities}
        loadStatus={async () => status}
        loadTraces={async () => populatedTraces}
        loadBenchmarks={loadBenchmarks}
      />,
      { wrapper: MemoryRouter },
    )

    const source = await screen.findByText('离线评测报告按实际类型标识')
    expect(source.closest('li')).toHaveTextContent('LIVE')
    expect(source.closest('li')).not.toHaveTextContent('EMPTY')
    expect(screen.getByText(/成功（ok） · 3 步 · 321 ms · Fallback 1/)).toBeInTheDocument()
    expect(screen.getByText(/覆盖 100.0% · 完整运行/)).toBeInTheDocument()
    expect(screen.getByText(/生成于/)).toBeInTheDocument()
    expect(loadBenchmarks).toHaveBeenCalledWith(
      { limit: 3 },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
  })

  it('可选 Trace 请求失败时保留健康与能力区块并局部降级', async () => {
    render(
      <DemoOverviewPage
        loadCapabilities={async () => capabilities}
        loadStatus={async () => status}
        loadTraces={async () => {
          throw new DemoServiceError('DEMO_ARTIFACT_UNAVAILABLE', '暂不可用')
        }}
        loadBenchmarks={async () => benchmarks}
      />,
      { wrapper: MemoryRouter },
    )

    expect(await screen.findByText('能力矩阵')).toBeInTheDocument()
    expect(screen.getByText(/Trace 摘要暂不可用/)).toBeInTheDocument()
    expect(screen.getByText('暂无最近 Benchmark')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('not_exposed 能力明确显示未开放而不是已实现', async () => {
    render(
      <DemoOverviewPage
        loadCapabilities={async () => capabilities}
        loadStatus={async () => status}
        loadTraces={async () => traces}
        loadBenchmarks={async () => benchmarks}
      />,
      { wrapper: MemoryRouter },
    )

    const row = await screen.findByText('安全实时演示')
    expect(row.closest('li')).toHaveTextContent('未开放')
    expect(row.closest('li')).not.toHaveTextContent('已实现')
  })

  it('空能力矩阵显示明确空状态', async () => {
    render(
      <DemoOverviewPage
        loadCapabilities={async () => ({ ...capabilities, capabilities: [] })}
        loadStatus={async () => ({ ...status, status: 'ready', dependencies: [] })}
        loadTraces={async () => traces}
        loadBenchmarks={async () => benchmarks}
      />,
      { wrapper: MemoryRouter },
    )

    expect(await screen.findByText('暂无能力信息')).toBeInTheDocument()
  })

  it('禁用错误给出安全提示并可重试', async () => {
    const user = userEvent.setup()
    const loadCapabilities = vi
      .fn()
      .mockRejectedValueOnce(
        new DemoServiceError('DEMO_DISABLED', '演示控制台后端能力未启用。'),
      )
      .mockResolvedValueOnce(capabilities)

    render(
      <DemoOverviewPage
        loadCapabilities={loadCapabilities}
        loadStatus={async () => status}
        loadTraces={async () => traces}
        loadBenchmarks={async () => benchmarks}
      />,
      { wrapper: MemoryRouter },
    )

    expect(await screen.findByRole('status')).toHaveTextContent('演示服务未启用')
    await user.click(screen.getByRole('button', { name: '重新加载' }))
    await waitFor(() => expect(loadCapabilities).toHaveBeenCalledTimes(2))
    expect(await screen.findByText('能力矩阵')).toBeInTheDocument()
  })

  it('网络错误不泄露底层异常正文', async () => {
    render(
      <DemoOverviewPage
        loadCapabilities={async () => {
          throw new DemoServiceError('DEMO_NETWORK_ERROR', '无法连接演示服务，请检查网络后重试。')
        }}
        loadStatus={async () => status}
        loadTraces={async () => traces}
        loadBenchmarks={async () => benchmarks}
      />,
      { wrapper: MemoryRouter },
    )

    expect(await screen.findByRole('alert')).toHaveTextContent('无法连接演示服务')
    expect(screen.queryByText(/traceback|password|postgres:\/\//i)).not.toBeInTheDocument()
  })
})
