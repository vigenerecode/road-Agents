import { useCallback } from 'react'
import { Link } from 'react-router-dom'

import { CapabilityMatrix } from '@/features/demo/components/CapabilityMatrix'
import { DemoState } from '@/features/demo/components/DemoState'
import { StatusCard } from '@/features/demo/components/StatusCard'
import { formatTraceStatus } from '@/features/demo/components/demoLabels'
import { describeDemoError } from '@/features/demo/components/demoStateCopy'
import { DemoServiceError } from '@/features/demo/demo.errors'
import { useDemoResource } from '@/features/demo/components/useDemoResource'
import {
  getDemoCapabilities,
  getDemoStatus,
  listBenchmarks,
  listTraces,
} from '@/features/demo/demo.service'

type Props = {
  loadCapabilities?: typeof getDemoCapabilities
  loadStatus?: typeof getDemoStatus
  loadTraces?: typeof listTraces
  loadBenchmarks?: typeof listBenchmarks
}

export function DemoOverviewPage({
  loadCapabilities = getDemoCapabilities,
  loadStatus = getDemoStatus,
  loadTraces = listTraces,
  loadBenchmarks = listBenchmarks,
}: Props) {
  const loader = useCallback(
    async (signal: AbortSignal) => {
      const [capabilities, status, traces, benchmarks] = await Promise.allSettled([
        loadCapabilities({ signal }),
        loadStatus({ signal }),
        loadTraces({ limit: 5 }, { signal }),
        loadBenchmarks({ limit: 3 }, { signal }),
      ] as const)
      if (capabilities.status === 'rejected') throw capabilities.reason
      if (status.status === 'rejected') throw status.reason
      return {
        capabilities: capabilities.value,
        status: status.value,
        traces: traces.status === 'fulfilled' ? traces.value : null,
        traceError: traces.status === 'rejected' ? traces.reason : null,
        benchmarks: benchmarks.status === 'fulfilled' ? benchmarks.value : null,
        benchmarkError: benchmarks.status === 'rejected' ? benchmarks.reason : null,
      }
    },
    [loadBenchmarks, loadCapabilities, loadStatus, loadTraces],
  )
  const { state, retry } = useDemoResource(loader)

  if (state.phase === 'loading') {
    return <DemoState kind="loading" title="正在加载演示总览" message="正在读取只读诊断数据。" />
  }
  if (state.phase === 'error') {
    const copy = describeDemoError(state.error, 'overview')
    return <DemoState {...copy} onRetry={retry} />
  }

  const { capabilities, status, traces, traceError, benchmarks, benchmarkError } = state.data
  const hasFixture = benchmarks?.items.some((item) => item.run_kind === 'fixture') ?? false
  const hasLive = benchmarks?.items.some((item) => item.run_kind === 'live') ?? false
  const benchmarkSource = benchmarks === null
    ? 'UNAVAILABLE'
    : hasFixture && hasLive
      ? 'MIXED'
      : hasFixture
        ? 'FIXTURE'
        : hasLive
          ? 'LIVE'
          : 'EMPTY'
  const liveCapability = capabilities.capabilities.find((item) => item.key === 'safe_live_demo')

  return (
    <div className="demo-page demo-overview">
      <header className="demo-page-header">
        <p className="demo-eyebrow">开发 / 面试演示，非患者服务</p>
        <h1>运行总览</h1>
        <p>只展示后端真实提供的健康、脱敏 Trace 与离线评测信息。</p>
      </header>

      <section aria-labelledby="source-heading">
        <h2 id="source-heading">数据来源</h2>
        <ul className="demo-source-list">
          <li><strong>LIVE</strong><span>健康与依赖状态来自当前 API</span></li>
          <li><strong>{benchmarkSource}</strong><span>离线评测报告按实际类型标识</span></li>
          <li><strong>{liveCapability?.status === 'available' ? 'LIVE' : 'DISABLED'}</strong><span>实时聊天安全演示</span></li>
        </ul>
      </section>

      <section aria-labelledby="readiness-heading">
        <h2 id="readiness-heading">运行就绪度</h2>
        <p><strong>API online：可访问</strong> · API 请求编号：{status.trace_id}</p>
        <p aria-live="polite">
          {status.status === 'ready' ? '当前服务已就绪' : status.status === 'degraded' ? '当前为降级状态' : '当前服务不可用'}
        </p>
        {status.dependencies.length ? (
          <div className="demo-card-grid">
            {status.dependencies.map((dependency) => <StatusCard key={dependency.name} dependency={dependency} />)}
          </div>
        ) : <p>暂无依赖状态</p>}
      </section>

      <section aria-labelledby="capability-heading">
        <h2 id="capability-heading">能力矩阵</h2>
        <CapabilityMatrix capabilities={capabilities.capabilities} />
      </section>

      <section className="demo-summary-grid" aria-label="最近工程记录">
        <article>
          <h2>最近 Trace</h2>
          {traces === null ? <p>{optionalErrorText('Trace', traceError)}</p> : traces.items.length ? (
            <ul>{traces.items.map((trace) => <li key={trace.trace_id}>
              <Link to={`/demo/traces/${encodeURIComponent(trace.trace_id)}`}>{trace.trace_id}</Link>
              <span>{trace.started_at ? ` · ${formatDate(trace.started_at)}` : ' · 时间未知'}</span>
              <span> · {formatTraceStatus(trace.status)} · {trace.step_count} 步 · {trace.total_latency_ms} ms · Fallback {trace.fallback_count}</span>
            </li>)}</ul>
          ) : <p>暂无最近 Trace</p>}
          <Link to="/demo/traces">查看全部 Trace</Link>
        </article>
        <article>
          <h2>最近 Benchmark</h2>
          {benchmarks === null ? <p>{optionalErrorText('Benchmark', benchmarkError)}</p> : benchmarks.items.length ? (
            <ul>{benchmarks.items.map((run) => <li key={run.run_id}>
              <Link to={`/demo/benchmarks/${encodeURIComponent(run.run_id)}`}>{run.run_id}</Link>
              <span> · {run.run_kind} · 覆盖 {(run.case_coverage * 100).toFixed(1)}% · {run.complete_run ? '完整运行' : '非完整运行'}</span>
              <span> · 生成于 {formatDate(run.artifact_generated_at)}</span>
            </li>)}</ul>
          ) : <p>暂无最近 Benchmark</p>}
          <Link to="/demo/benchmarks">查看全部 Benchmark</Link>
        </article>
      </section>

      <section aria-labelledby="limits-heading">
        <h2 id="limits-heading">当前限制</h2>
        <p>依赖可用、Trace 完成或评测分数均不代表医疗结论正确。API Trace 与 Agent Trace 尚未建立安全关联；Fixture 只验证评测链路，不是生产模型或医疗系统质量基线。患者历史、真实认证、结构化风险与安全实时演示当前未开放。</p>
      </section>
    </div>
  )
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'short',
    timeStyle: 'medium',
  }).format(new Date(value))
}

function optionalErrorText(label: 'Trace' | 'Benchmark', error: unknown) {
  if (!(error instanceof DemoServiceError)) return `${label} 摘要暂不可用`
  const requestId = error.traceId ? ` · API 请求编号：${error.traceId}` : ''
  return `${label} 摘要暂不可用（${error.code}）${requestId}`
}
