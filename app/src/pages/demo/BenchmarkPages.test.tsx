import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { DemoServiceError } from '@/features/demo/demo.errors'
import type {
  BenchmarkDetailResponse,
  BenchmarkListResponse,
} from '@/features/demo/demo.types'
import { BenchmarkDetailPage } from './BenchmarkDetailPage'
import { BenchmarkListPage } from './BenchmarkListPage'

const envelope = {
  schema_version: 1 as const,
  trace_id: 'api-benchmark',
  generated_at: '2026-07-11T10:00:00Z',
}
const summary = {
  run_id: 'mvp-fixture',
  run_kind: 'fixture' as const,
  dataset_name: 'mvp-observations',
  dataset_version: '1',
  git_commit: 'abcdef1',
  artifact_generated_at: '2026-07-11T09:00:00Z',
  dataset_cases: 12,
  observed_cases: 12,
  case_coverage: 1,
  complete_run: true,
}
const list: BenchmarkListResponse = {
  ...envelope,
  limit: 20,
  next_cursor: null,
  items: [summary],
}
const detail: BenchmarkDetailResponse = {
  ...envelope,
  benchmark: {
    summary,
    tool_selection: {
      macro_precision: 0.8,
      macro_recall: 0.75,
      macro_f1: 0.77,
      exact_match_rate: 0.7,
      permission_violation_rate: 0.05,
      duplicate_call_rate: 0.1,
    },
    retrieval: {
      status: 'not_evaluated',
      reason: 'fixture_without_retrieval_labels',
      evaluated_cases: null,
      top_k: null,
      mean_recall_at_k: null,
      mean_mrr: null,
      mean_context_precision_at_k: null,
    },
    agent: {
      tool_execution_count: 8,
      tool_success_rate: 0.9,
      timeout_rate: 0.05,
      fallback_rate: 0.1,
      average_steps: 2.5,
      p50_latency_ms: 120,
      p95_latency_ms: 900,
    },
    rule_compliance: { pass_rate: 0.8, mean_required_term_coverage: 0.7 },
    failed_cases: [],
    limitations: ['仅验证评测链路。'],
  },
}

describe('Benchmark pages', () => {
  it('列表对 fixture 在首个关键视区展示非生产基线警告', async () => {
    render(
      <MemoryRouter>
        <BenchmarkListPage loadBenchmarks={async () => list} />
      </MemoryRouter>,
    )
    expect(await screen.findByRole('note')).toHaveTextContent(
      '演示 Fixture：用于验证评测链路，不代表生产模型或医疗系统质量。',
    )
    expect(screen.getByRole('link', { name: 'mvp-fixture' })).toHaveAttribute(
      'href',
      '/demo/benchmarks/mvp-fixture',
    )
    expect(screen.getByRole('columnheader', { name: 'Git Commit' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: '生成时间' })).toBeInTheDocument()
    expect(screen.getByText('abcdef1')).toBeInTheDocument()
  })

  it('列表为空时显示明确空状态', async () => {
    render(
      <MemoryRouter>
        <BenchmarkListPage loadBenchmarks={async () => ({ ...list, items: [] })} />
      </MemoryRouter>,
    )
    expect(await screen.findByText('暂无 Benchmark 记录')).toBeInTheDocument()
  })

  it('详情保留未评估、P50/P95、权限违规和失败案例空态', async () => {
    render(
      <BenchmarkDetailPage runId="mvp-fixture" loadBenchmark={async () => detail} />,
    )

    expect(await screen.findByRole('note')).toHaveTextContent('不代表生产模型或医疗系统质量')
    expect(screen.getAllByText('未评估').length).toBeGreaterThanOrEqual(1)
    expect(screen.queryByText(/^0$/)).not.toBeInTheDocument()
    const metrics = screen.getByRole('region', { name: 'Benchmark 指标' })
    expect(within(metrics).getByText('P50 延迟')).toBeInTheDocument()
    expect(within(metrics).getByText('120 ms')).toBeInTheDocument()
    expect(within(metrics).getByText('P95 延迟')).toBeInTheDocument()
    expect(within(metrics).getByText('900 ms')).toBeInTheDocument()
    const permissionMetric = within(metrics).getByText('权限违规率').closest('div')
    expect(permissionMetric).toHaveTextContent('5.0%')
    const exactMatchMetric = within(metrics)
      .getByText('工具精确匹配率')
      .closest('div')
    expect(exactMatchMetric).toHaveTextContent('70.0%')
    expect(within(metrics).getByText('工具执行次数')).toBeInTheDocument()
    expect(within(metrics).getByText('8')).toBeInTheDocument()
    expect(within(metrics).getByText('规则术语覆盖')).toBeInTheDocument()
    expect(within(metrics).getByText('检索未评估原因')).toBeInTheDocument()
    expect(
      within(metrics).getByText('fixture_without_retrieval_labels'),
    ).toBeInTheDocument()
    expect(screen.getByText('本次报告未列出失败案例')).toBeInTheDocument()
  })

  it('详情 404 与 schema 异常安全降级', async () => {
    const { rerender } = render(
      <BenchmarkDetailPage
        runId="missing"
        loadBenchmark={async () => {
          throw new DemoServiceError('DEMO_BENCHMARK_NOT_FOUND', 'Benchmark 记录不存在。')
        }}
      />,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('Benchmark 记录不存在')

    rerender(
      <BenchmarkDetailPage
        runId="bad"
        loadBenchmark={async () => {
          throw new DemoServiceError('DEMO_SCHEMA_MISMATCH', '演示服务返回了无法识别的数据。')
        }}
      />,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('Benchmark 数据格式异常')
  })
})
