import { useCallback } from 'react'
import { Link } from 'react-router-dom'

import { DemoState } from '@/features/demo/components/DemoState'
import { describeDemoError } from '@/features/demo/components/demoStateCopy'
import { useDemoResource } from '@/features/demo/components/useDemoResource'
import { listBenchmarks } from '@/features/demo/demo.service'

const fixtureWarning = '演示 Fixture：用于验证评测链路，不代表生产模型或医疗系统质量。'

export function BenchmarkListPage({ loadBenchmarks = listBenchmarks }: { loadBenchmarks?: typeof listBenchmarks }) {
  const loader = useCallback((signal: AbortSignal) => loadBenchmarks({ limit: 50 }, { signal }), [loadBenchmarks])
  const { state, retry } = useDemoResource(loader)
  if (state.phase === 'loading') return <DemoState kind="loading" title="正在加载 Benchmark" />
  if (state.phase === 'error') return <DemoState {...describeDemoError(state.error, 'benchmark')} onRetry={retry} />
  if (state.data.items.length === 0) return <DemoState kind="empty" title="暂无 Benchmark 记录" message="后端当前没有可展示的离线评测报告。" />
  const hasFixture = state.data.items.some((item) => item.run_kind === 'fixture')

  return (
    <div className="demo-page">
      <header className="demo-page-header"><h1>离线 Benchmark</h1><p>分数用于工程评测链路，不构成医疗效果或生产性能声明。</p></header>
      {hasFixture ? <aside className="demo-fixture-banner" role="note">{fixtureWarning}</aside> : null}
      <div className="demo-table-scroll" tabIndex={0} aria-label="Benchmark 表格横向滚动区域">
        <table><caption>Benchmark 运行列表</caption><thead><tr><th scope="col">运行 ID</th><th scope="col">类型</th><th scope="col">数据集版本</th><th scope="col">Git Commit</th><th scope="col">生成时间</th><th scope="col">覆盖率</th><th scope="col">完整运行</th></tr></thead>
          <tbody>{state.data.items.map((run) => <tr key={run.run_id}><th scope="row"><Link to={`/demo/benchmarks/${encodeURIComponent(run.run_id)}`}>{run.run_id}</Link></th><td>{run.run_kind}</td><td>{run.dataset_name} / {run.dataset_version}</td><td>{run.git_commit}</td><td>{formatDate(run.artifact_generated_at)}</td><td>{(run.case_coverage * 100).toFixed(1)}%（{run.observed_cases}/{run.dataset_cases}）</td><td>{run.complete_run ? '是' : '否'}</td></tr>)}</tbody>
        </table>
      </div>
    </div>
  )
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'short',
    timeStyle: 'medium',
  }).format(new Date(value))
}
