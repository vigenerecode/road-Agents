import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { DemoServiceError } from '@/features/demo/demo.errors'
import type { TraceDetailResponse, TraceListResponse } from '@/features/demo/demo.types'
import { TraceDetailPage } from './TraceDetailPage'
import { TraceListPage } from './TraceListPage'

const envelope = {
  schema_version: 1 as const,
  trace_id: 'api-trace',
  generated_at: '2026-07-11T10:00:00Z',
}

const summary = {
  trace_id: 'trace-safe-1',
  started_at: '2026-07-11T09:00:00Z',
  status: 'ok' as const,
  step_count: 3,
  total_latency_ms: 321,
  tool_call_count: 1,
  fallback_count: 1,
  evidence_count: 4,
}

const list: TraceListResponse = {
  ...envelope,
  limit: 20,
  next_cursor: null,
  items: [summary],
}

const detail: TraceDetailResponse = {
  ...envelope,
  trace: {
    summary,
    events: [
      {
        trace_id: summary.trace_id,
        step: 3,
        node: 'evidence_critic',
        schema_version: 2,
        tool_name: null,
        latency_ms: 20,
        status: 'ok',
        error_type: null,
        retry_count: 1,
        fallback_from: 'doc_rag_search',
        evidence_count: 4,
        event_code: 'EVIDENCE_SAFE_FALLBACK',
        ts: 3,
      },
      {
        trace_id: summary.trace_id,
        step: 1,
        node: 'unknown',
        schema_version: 2,
        tool_name: null,
        latency_ms: null,
        status: 'skipped',
        error_type: null,
        retry_count: 0,
        fallback_from: null,
        evidence_count: null,
        event_code: null,
        ts: 1,
      },
    ],
  },
}

describe('Trace pages', () => {
  it('列表使用带表头和标题的语义表格并链接详情', async () => {
    render(
      <MemoryRouter>
        <TraceListPage loadTraces={async () => list} />
      </MemoryRouter>,
    )

    const table = await screen.findByRole('table', { name: 'Agent Trace 列表' })
    expect(within(table).getByRole('columnheader', { name: 'Trace ID' })).toBeInTheDocument()
    expect(within(table).getByRole('link', { name: 'trace-safe-1' })).toHaveAttribute(
      'href',
      '/demo/traces/trace-safe-1',
    )
  })

  it('列表为空时不伪造记录', async () => {
    render(
      <MemoryRouter>
        <TraceListPage loadTraces={async () => ({ ...list, items: [] })} />
      </MemoryRouter>,
    )
    expect(await screen.findByText('暂无 Trace 记录')).toBeInTheDocument()
  })

  it('详情按 step 排序并展示 retry、fallback、evidence 和未知节点兜底', async () => {
    const user = userEvent.setup()
    const copyTraceId = vi.fn(async () => undefined)
    const loadTrace = vi.fn(async (traceId: string) => ({
      ...detail,
      trace: {
        ...detail.trace,
        summary: { ...detail.trace.summary, trace_id: traceId },
      },
    }))
    const { rerender } = render(
      <TraceDetailPage
        traceId="trace-safe-1"
        loadTrace={loadTrace}
        copyTraceId={copyTraceId}
      />,
    )

    const timeline = await screen.findByRole('list', { name: 'Trace 执行时间线' })
    const items = within(timeline).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent('未知步骤')
    expect(items[1]).toHaveTextContent('证据审查')
    expect(items[1]).toHaveTextContent('重试 1 次')
    expect(items[1]).toHaveTextContent('从 doc_rag_search 降级')
    expect(items[1]).toHaveTextContent('证据 4 条')
    expect(screen.queryByRole('main')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '复制 Trace ID' }))
    expect(copyTraceId).toHaveBeenCalledWith('trace-safe-1')
    expect(screen.getByText('Trace ID 已复制')).toBeInTheDocument()

    rerender(
      <TraceDetailPage
        traceId="trace-safe-2"
        loadTrace={loadTrace}
        copyTraceId={copyTraceId}
      />,
    )
    expect(await screen.findByText('trace-safe-2')).toBeInTheDocument()
    expect(screen.queryByText('Trace ID 已复制')).not.toBeInTheDocument()
  })

  it('详情 404 与 malformed 分别显示稳定状态', async () => {
    const { rerender } = render(
      <TraceDetailPage
        traceId="missing"
        loadTrace={async () => {
          throw new DemoServiceError('DEMO_TRACE_NOT_FOUND', 'Trace 记录不存在。')
        }}
      />,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('Trace 记录不存在')

    rerender(
      <TraceDetailPage
        traceId="bad"
        loadTrace={async () => {
          throw new DemoServiceError('DEMO_TRACE_MALFORMED', 'Trace 记录格式无效。')
        }}
      />,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('Trace 数据格式异常')
  })

  it('路由从 A 切到 B 时立即回到 loading，不在 B 地址下展示 A 数据', async () => {
    let resolveA!: (value: TraceDetailResponse) => void
    let resolveB!: (value: TraceDetailResponse) => void
    const loadTrace = vi.fn((traceId: string) =>
      new Promise<TraceDetailResponse>((resolve) => {
        if (traceId === 'trace-safe-1') resolveA = resolve
        else resolveB = resolve
      }),
    )
    const { rerender } = render(
      <TraceDetailPage traceId="trace-safe-1" loadTrace={loadTrace} />,
    )

    resolveA(detail)
    expect(await screen.findByText('trace-safe-1')).toBeInTheDocument()

    rerender(<TraceDetailPage traceId="trace-safe-2" loadTrace={loadTrace} />)

    expect(screen.getByRole('status')).toHaveTextContent('正在加载 Trace 详情')
    expect(screen.queryByText('trace-safe-1')).not.toBeInTheDocument()

    resolveB({
      ...detail,
      trace: {
        ...detail.trace,
        summary: { ...detail.trace.summary, trace_id: 'trace-safe-2' },
      },
    })
    expect(await screen.findByText('trace-safe-2')).toBeInTheDocument()
  })
})
