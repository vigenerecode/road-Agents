import { useCallback, useState } from 'react'
import { useParams } from 'react-router-dom'

import { DemoState } from '@/features/demo/components/DemoState'
import { TraceTimeline } from '@/features/demo/components/TraceTimeline'
import { copyText } from '@/features/demo/components/copyText'
import { formatTraceStatus } from '@/features/demo/components/demoLabels'
import { describeDemoError } from '@/features/demo/components/demoStateCopy'
import { useDemoResource } from '@/features/demo/components/useDemoResource'
import { getTrace } from '@/features/demo/demo.service'

type Props = {
  traceId?: string
  loadTrace?: typeof getTrace
  copyTraceId?: (value: string) => Promise<void>
}

export function TraceDetailPage({
  traceId: traceIdProp,
  loadTrace = getTrace,
  copyTraceId = copyText,
}: Props) {
  const params = useParams()
  const traceId = traceIdProp ?? params.traceId ?? ''
  const [copyResult, setCopyResult] = useState<{
    traceId: string
    status: 'copied' | 'failed'
  } | null>(null)
  const loader = useCallback((signal: AbortSignal) => loadTrace(traceId, { signal }), [loadTrace, traceId])
  const { state, retry } = useDemoResource(loader)
  if (!traceId) return <DemoState kind="error" title="Trace 编号无效" message="路由中缺少 Trace ID。" />
  if (state.phase === 'loading') return <DemoState kind="loading" title="正在加载 Trace 详情" />
  if (state.phase === 'error') return <DemoState {...describeDemoError(state.error, 'trace')} onRetry={retry} />

  const { summary, events } = state.data.trace
  return (
    <div className="demo-page demo-detail-layout">
      <section aria-labelledby="trace-detail-heading">
        <header className="demo-page-header">
          <div className="demo-id-row">
            <p className="demo-id">{summary.trace_id}</p>
            <button
              className="demo-copy-button"
              type="button"
              onClick={async () => {
                try {
                  await copyTraceId(summary.trace_id)
                  setCopyResult({ traceId: summary.trace_id, status: 'copied' })
                } catch {
                  setCopyResult({ traceId: summary.trace_id, status: 'failed' })
                }
              }}
            >
              复制 Trace ID
            </button>
          </div>
          <h1 id="trace-detail-heading">Trace 执行详情</h1>
          <p>时间线已按 step 排序，仅包含脱敏工程事件。</p>
          <p aria-live="polite">
            {copyResult?.traceId === summary.trace_id && copyResult.status === 'copied'
              ? 'Trace ID 已复制'
              : copyResult?.traceId === summary.trace_id && copyResult.status === 'failed'
                ? '复制失败，请手动选择 Trace ID'
                : ''}
          </p>
        </header>
        <TraceTimeline events={events} />
      </section>
      <aside aria-labelledby="trace-summary-heading">
        <h2 id="trace-summary-heading">运行摘要</h2>
        <dl><dt>状态</dt><dd>{formatTraceStatus(summary.status)}</dd><dt>步骤</dt><dd>{summary.step_count}</dd><dt>总耗时</dt><dd>{summary.total_latency_ms} ms</dd><dt>工具调用</dt><dd>{summary.tool_call_count}</dd><dt>Fallback</dt><dd>{summary.fallback_count}</dd><dt>证据计数</dt><dd>{summary.evidence_count}</dd></dl>
      </aside>
    </div>
  )
}
