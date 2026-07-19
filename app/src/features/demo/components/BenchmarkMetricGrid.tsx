import type { BenchmarkDetail } from '../demo.types'

const percent = (value: number | null) => (value === null ? '未评估' : `${(value * 100).toFixed(1)}%`)
const number = (value: number | null, suffix = '') => (value === null ? '未评估' : `${value}${suffix}`)

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="demo-metric">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

export function BenchmarkMetricGrid({ benchmark }: { benchmark: BenchmarkDetail }) {
  const { tool_selection: tools, retrieval, agent, rule_compliance: rules } = benchmark
  return (
    <section className="demo-metrics" aria-label="Benchmark 指标">
      <h2>指标详情</h2>
      <dl className="demo-metric-grid">
        {tools ? (
          <>
            <Metric label="工具 Precision" value={percent(tools.macro_precision)} />
            <Metric label="工具 Recall" value={percent(tools.macro_recall)} />
            <Metric label="工具 F1" value={percent(tools.macro_f1)} />
            <Metric label="工具精确匹配率" value={percent(tools.exact_match_rate)} />
            <Metric label="权限违规率" value={percent(tools.permission_violation_rate)} />
            <Metric label="重复调用率" value={percent(tools.duplicate_call_rate)} />
          </>
        ) : null}
        {retrieval ? (
          <>
            <Metric label="检索评估状态" value={retrieval.status === 'not_evaluated' ? '未评估' : '已评估'} />
            <Metric label="检索未评估原因" value={retrieval.reason ?? '未提供'} />
            <Metric label="检索评估案例" value={number(retrieval.evaluated_cases)} />
            <Metric label="检索 Top K" value={number(retrieval.top_k)} />
            <Metric label="Recall@K" value={percent(retrieval.mean_recall_at_k)} />
            <Metric label="MRR" value={percent(retrieval.mean_mrr)} />
            <Metric label="Context Precision" value={percent(retrieval.mean_context_precision_at_k)} />
          </>
        ) : null}
        {agent ? (
          <>
            <Metric label="工具执行次数" value={number(agent.tool_execution_count)} />
            <Metric label="工具成功率" value={percent(agent.tool_success_rate)} />
            <Metric label="超时率" value={percent(agent.timeout_rate)} />
            <Metric label="Fallback 率" value={percent(agent.fallback_rate)} />
            <Metric label="平均步数" value={number(agent.average_steps)} />
            <Metric label="P50 延迟" value={number(agent.p50_latency_ms, ' ms')} />
            <Metric label="P95 延迟" value={number(agent.p95_latency_ms, ' ms')} />
          </>
        ) : null}
        {rules ? (
          <>
            <Metric label="规则通过率" value={percent(rules.pass_rate)} />
            <Metric label="规则术语覆盖" value={percent(rules.mean_required_term_coverage)} />
          </>
        ) : null}
      </dl>
      {!tools && !retrieval && !agent && !rules ? <p>此报告没有可展示指标</p> : null}
    </section>
  )
}
