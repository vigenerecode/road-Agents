import { useCallback } from 'react'
import { Link } from 'react-router-dom'

import { DemoState } from '@/features/demo/components/DemoState'
import { formatTraceStatus } from '@/features/demo/components/demoLabels'
import { describeDemoError } from '@/features/demo/components/demoStateCopy'
import { useDemoResource } from '@/features/demo/components/useDemoResource'
import { listTraces } from '@/features/demo/demo.service'

export function TraceListPage({ loadTraces = listTraces }: { loadTraces?: typeof listTraces }) {
  const loader = useCallback((signal: AbortSignal) => loadTraces({ limit: 50 }, { signal }), [loadTraces])
  const { state, retry } = useDemoResource(loader)
  if (state.phase === 'loading') return <DemoState kind="loading" title="正在加载 Trace" />
  if (state.phase === 'error') return <DemoState {...describeDemoError(state.error, 'trace')} onRetry={retry} />
  if (state.data.items.length === 0) return <DemoState kind="empty" title="暂无 Trace 记录" message="后端当前没有可安全展示的脱敏 Trace。" />

  return (
    <div className="demo-page">
      <header className="demo-page-header"><h1>Agent Trace</h1><p>仅展示稳定白名单事件，不包含患者文本、prompt 或工具参数。</p></header>
      <div className="demo-table-scroll" tabIndex={0} aria-label="Trace 表格横向滚动区域">
        <table>
          <caption>Agent Trace 列表</caption>
          <thead><tr><th scope="col">Trace ID</th><th scope="col">开始时间</th><th scope="col">状态</th><th scope="col">步数</th><th scope="col">耗时</th><th scope="col">工具 / 降级 / 证据</th></tr></thead>
          <tbody>{state.data.items.map((trace) => (
            <tr key={trace.trace_id}>
              <th scope="row"><Link to={`/demo/traces/${encodeURIComponent(trace.trace_id)}`}>{trace.trace_id}</Link></th>
              <td>{trace.started_at ? formatDate(trace.started_at) : '未知'}</td><td>{formatTraceStatus(trace.status)}</td><td>{trace.step_count}</td><td>{trace.total_latency_ms} ms</td>
              <td>{trace.tool_call_count} / {trace.fallback_count} / {trace.evidence_count}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </div>
  )
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium' }).format(new Date(value))
}
