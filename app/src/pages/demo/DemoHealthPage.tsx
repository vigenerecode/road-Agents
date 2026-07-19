import { useCallback } from 'react'

import { DemoState } from '@/features/demo/components/DemoState'
import { describeDemoError } from '@/features/demo/components/demoStateCopy'
import { StatusCard } from '@/features/demo/components/StatusCard'
import { useDemoResource } from '@/features/demo/components/useDemoResource'
import { getDemoStatus } from '@/features/demo/demo.service'

export function DemoHealthPage({ loadStatus = getDemoStatus }: { loadStatus?: typeof getDemoStatus }) {
  const loader = useCallback((signal: AbortSignal) => loadStatus({ signal }), [loadStatus])
  const { state, retry } = useDemoResource(loader)

  if (state.phase === 'loading') return <DemoState kind="loading" title="正在加载健康状态" />
  if (state.phase === 'error') return <DemoState {...describeDemoError(state.error, 'health')} onRetry={retry} />

  const { status, dependencies, generated_at, trace_id } = state.data
  return (
    <div className="demo-page">
      <header className="demo-page-header">
        <p className="demo-eyebrow">工程运行诊断</p>
        <h1>API 与依赖健康</h1>
        <p>API 可访问不等于证据链已就绪，也不代表医疗回答正确。</p>
      </header>
      <section aria-labelledby="api-health-heading">
        <h2 id="api-health-heading">API 状态</h2>
        <p aria-live="polite"><strong>API 可访问</strong> · 聚合状态：{status}</p>
        <p className="demo-id">API 请求编号：{trace_id}</p>
        <p>更新时间：{formatDate(generated_at)}</p>
      </section>
      <section aria-labelledby="dependency-heading">
        <h2 id="dependency-heading">依赖与证据 readiness</h2>
        {dependencies.length ? (
          <div className="demo-card-grid">{dependencies.map((item) => <StatusCard key={item.name} dependency={item} />)}</div>
        ) : <p>暂无依赖状态</p>}
      </section>
    </div>
  )
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'medium' }).format(new Date(value))
}
