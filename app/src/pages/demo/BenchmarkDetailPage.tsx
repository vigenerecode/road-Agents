import { useCallback } from 'react'
import { useParams } from 'react-router-dom'

import { BenchmarkMetricGrid } from '@/features/demo/components/BenchmarkMetricGrid'
import { DemoState } from '@/features/demo/components/DemoState'
import { describeDemoError } from '@/features/demo/components/demoStateCopy'
import { useDemoResource } from '@/features/demo/components/useDemoResource'
import { getBenchmark } from '@/features/demo/demo.service'

const fixtureWarning = '演示 Fixture：用于验证评测链路，不代表生产模型或医疗系统质量。'

type Props = { runId?: string; loadBenchmark?: typeof getBenchmark }

export function BenchmarkDetailPage({ runId: runIdProp, loadBenchmark = getBenchmark }: Props) {
  const params = useParams()
  const runId = runIdProp ?? params.runId ?? ''
  const loader = useCallback((signal: AbortSignal) => loadBenchmark(runId, { signal }), [loadBenchmark, runId])
  const { state, retry } = useDemoResource(loader)
  if (!runId) return <DemoState kind="error" title="Benchmark 编号无效" message="路由中缺少运行 ID。" />
  if (state.phase === 'loading') return <DemoState kind="loading" title="正在加载 Benchmark 详情" />
  if (state.phase === 'error') return <DemoState {...describeDemoError(state.error, 'benchmark')} onRetry={retry} />

  const benchmark = state.data.benchmark
  const { summary } = benchmark
  return (
    <div className="demo-page">
      <header className="demo-page-header"><p className="demo-id">{summary.run_id}</p><h1>Benchmark 详情</h1><p>{summary.dataset_name} / {summary.dataset_version} · {summary.run_kind}</p></header>
      {summary.run_kind === 'fixture' ? <aside className="demo-fixture-banner" role="note">{fixtureWarning}</aside> : null}
      <section aria-labelledby="coverage-heading"><h2 id="coverage-heading">运行覆盖</h2><dl className="demo-metric-grid"><div><dt>Case 覆盖</dt><dd>{(summary.case_coverage * 100).toFixed(1)}%</dd></div><div><dt>观察数</dt><dd>{summary.observed_cases} / {summary.dataset_cases}</dd></div><div><dt>完整运行</dt><dd>{summary.complete_run ? '是' : '否'}</dd></div></dl></section>
      <BenchmarkMetricGrid benchmark={benchmark} />
      <section aria-labelledby="failures-heading"><h2 id="failures-heading">失败案例</h2>{benchmark.failed_cases.length ? <ul>{benchmark.failed_cases.map((item) => <li key={item.case_id}><strong>{item.case_id}</strong><p>类别：{item.failure_categories.join('、') || '未分类'}</p><p>指标标记：{item.metric_flags.join('、') || '无'}</p><p>标签：{item.tags.join('、') || '无'}</p></li>)}</ul> : <p>本次报告未列出失败案例</p>}</section>
      <section aria-labelledby="limitations-heading"><h2 id="limitations-heading">报告限制</h2>{benchmark.limitations.length ? <ul>{benchmark.limitations.map((item) => <li key={item}>{item}</li>)}</ul> : <p>报告未提供额外限制说明</p>}</section>
    </div>
  )
}
