import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  getBenchmark,
  getDemoCapabilities,
  getDemoStatus,
  getTrace,
  listBenchmarks,
  listTraces,
} from './demo.service'
import { DemoServiceError } from './demo.errors'

const envelope = {
  schema_version: 1,
  trace_id: 'api-request-1',
  generated_at: '2026-07-11T12:00:00Z',
}

const traceSummary = {
  trace_id: 'agent-trace-1',
  started_at: '2026-07-11T11:59:00Z',
  status: 'ok',
  step_count: 1,
  total_latency_ms: 25,
  tool_call_count: 1,
  fallback_count: 0,
  evidence_count: 2,
}

const benchmarkSummary = {
  run_id: 'mvp-fixture',
  run_kind: 'fixture',
  dataset_name: 'medical-agent-mvp',
  dataset_version: '1.0',
  git_commit: 'unknown',
  artifact_generated_at: '2026-07-11T10:00:00Z',
  dataset_cases: 12,
  observed_cases: 12,
  case_coverage: 1,
  complete_run: true,
}

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function benchmarkDetailResponse(
  benchmarkOverrides: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    ...envelope,
    benchmark: {
      summary: benchmarkSummary,
      tool_selection: null,
      retrieval: null,
      agent: null,
      rule_compliance: null,
      failed_cases: [],
      limitations: [],
      ...benchmarkOverrides,
    },
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('demo service', () => {
  it('6 个 GET 使用 API_BASE、no-store、JSON Accept 和 AbortSignal', async () => {
    const controller = new AbortController()
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
      void init
      const path = new URL(String(input)).pathname
      if (path.endsWith('/capabilities')) {
        return jsonResponse({
          ...envelope,
          capabilities: [
            {
              key: 'chat_stream',
              status: 'available',
              label: '流式问诊',
              description: '患者端真实 POST SSE 聊天能力',
            },
          ],
        })
      }
      if (path.endsWith('/status')) {
        return jsonResponse({
          ...envelope,
          status: 'degraded',
          dependencies: [
            {
              name: 'vector_store',
              status: 'not_ready',
              ok: true,
              ready: false,
              code: 'VECTOR_STORE_NOT_READY',
            },
          ],
        })
      }
      if (path.endsWith('/traces')) {
        return jsonResponse({
          ...envelope,
          items: [traceSummary],
          next_cursor: null,
          limit: 20,
        })
      }
      if (path.endsWith('/traces/agent-trace-1')) {
        return jsonResponse({
          ...envelope,
          trace: {
            summary: traceSummary,
            events: [
              {
                trace_id: 'agent-trace-1',
                step: 1,
                node: 'tool_call',
                schema_version: 2,
                tool_name: 'doc_rag_search',
                latency_ms: 25,
                status: 'ok',
                error_type: null,
                retry_count: 0,
                fallback_from: null,
                evidence_count: 2,
                event_code: 'TOOL_EVIDENCE',
                ts: 1720000000.25,
              },
            ],
          },
        })
      }
      if (path.endsWith('/benchmarks')) {
        return jsonResponse({
          ...envelope,
          items: [benchmarkSummary],
          next_cursor: null,
          limit: 20,
        })
      }
        return jsonResponse({
        ...envelope,
        benchmark: {
          summary: benchmarkSummary,
          tool_selection: {
            macro_precision: null,
            macro_recall: null,
            macro_f1: null,
            exact_match_rate: null,
            permission_violation_rate: null,
            duplicate_call_rate: null,
          },
          retrieval: {
            status: 'not_evaluated',
            reason: 'no_cases_with_relevant_doc_ids',
            evaluated_cases: null,
            top_k: null,
            mean_recall_at_k: null,
            mean_mrr: null,
            mean_context_precision_at_k: null,
          },
          agent: null,
          rule_compliance: null,
          failed_cases: [],
          limitations: ['演示 Fixture，不代表生产系统质量'],
        },
        })
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    await Promise.all([
      getDemoCapabilities({ signal: controller.signal }),
      getDemoStatus({ signal: controller.signal }),
      listTraces({}, { signal: controller.signal }),
      getTrace('agent-trace-1', { signal: controller.signal }),
      listBenchmarks({}, { signal: controller.signal }),
      getBenchmark('mvp-fixture', { signal: controller.signal }),
    ])

    expect(fetchMock).toHaveBeenCalledTimes(6)
    for (const [url, init] of fetchMock.mock.calls) {
      expect(String(url)).toMatch(
        /^http:\/\/localhost:8080\/api\/v1\/demo\//,
      )
      expect(init).toMatchObject({
        method: 'GET',
        cache: 'no-store',
        signal: controller.signal,
        headers: { Accept: 'application/json' },
      })
    }
  })

  it('列表查询正确编码 limit 和 cursor', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({
        ...envelope,
        items: [],
        next_cursor: null,
        limit: 7,
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    await listTraces({ limit: 7, cursor: 'next/+ page' })

    expect(fetchMock).toHaveBeenCalledWith(
      'http://localhost:8080/api/v1/demo/traces?limit=7&cursor=next%2F%2B+page',
      expect.any(Object),
    )
  })

  it('保留 Benchmark 的 null 和 not_evaluated，不转换为 0', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse({
          ...envelope,
          benchmark: {
            summary: benchmarkSummary,
            tool_selection: null,
            retrieval: {
              status: 'not_evaluated',
              reason: null,
              evaluated_cases: null,
              top_k: null,
              mean_recall_at_k: null,
              mean_mrr: null,
              mean_context_precision_at_k: null,
            },
            agent: null,
            rule_compliance: null,
            failed_cases: [],
            limitations: [],
          },
        }),
      ),
    )

    const result = await getBenchmark('mvp-fixture')

    expect(result.benchmark.retrieval?.status).toBe('not_evaluated')
    expect(result.benchmark.retrieval?.mean_mrr).toBeNull()
    expect(result.benchmark.tool_selection).toBeNull()
  })

  it('拒绝包含白名单之外字段的成功响应', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse({
          ...envelope,
          capabilities: [],
          raw_patient_text: '不得进入前端',
        }),
      ),
    )

    await expect(getDemoCapabilities()).rejects.toMatchObject({
      code: 'DEMO_SCHEMA_MISMATCH',
      message: '演示服务返回了无法识别的数据。',
    })
  })

  it('后端门禁关闭的通用 404 映射为 disabled', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse(
          {
            code: 'NOT_FOUND',
            message: '资源不存在',
            trace_id: 'api-disabled-1',
          },
          404,
        ),
      ),
    )

    await expect(getDemoStatus()).rejects.toMatchObject({
      code: 'DEMO_DISABLED',
      message: '演示控制台后端能力未启用。',
      traceId: 'api-disabled-1',
      status: 404,
    })
  })

  it('资源不存在时保留稳定业务 code，不误判为门禁关闭', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse(
          {
            code: 'DEMO_TRACE_NOT_FOUND',
            message: 'Trace 记录不存在',
            trace_id: 'api-not-found-1',
          },
          404,
        ),
      ),
    )

    await expect(getTrace('missing')).rejects.toMatchObject({
      code: 'DEMO_TRACE_NOT_FOUND',
      message: 'Trace 记录不存在。',
      traceId: 'api-not-found-1',
      status: 404,
    })
  })

  it('网络异常映射为安全错误且不透传异常文本', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new Error('postgresql://secret-user:secret@internal-db')
      }),
    )

    const error = await getDemoStatus().catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(DemoServiceError)
    expect(error).toMatchObject({
      code: 'DEMO_NETWORK_ERROR',
      message: '无法连接演示服务，请检查网络后重试。',
    })
    expect(String(error)).not.toContain('postgresql')
    expect(String(error)).not.toContain('secret')
  })

  it('畸形 JSON 映射为稳定错误且不包含原始响应', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response('{"secret":"unterminated', {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    )

    const error = await listBenchmarks().catch((caught: unknown) => caught)

    expect(error).toMatchObject({
      code: 'DEMO_MALFORMED_RESPONSE',
      message: '演示服务响应格式无效。',
    })
    expect(String(error)).not.toContain('secret')
  })

  it('畸形 JSON 使用安全的 X-Trace-ID 作为关联号', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response('{invalid-json', {
          status: 200,
          headers: { 'X-Trace-ID': 'api-header-malformed' },
        }),
      ),
    )

    await expect(getDemoStatus()).rejects.toMatchObject({
      code: 'DEMO_MALFORMED_RESPONSE',
      traceId: 'api-header-malformed',
    })
  })

  it('成功响应 schema mismatch 使用安全的 X-Trace-ID', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            ...envelope,
            status: 'ready',
            dependencies: [],
            unexpected: 'not allowed',
          }),
          {
            status: 200,
            headers: {
              'Content-Type': 'application/json',
              'X-Trace-ID': 'api-header-schema',
            },
          },
        ),
      ),
    )

    await expect(getDemoStatus()).rejects.toMatchObject({
      code: 'DEMO_SCHEMA_MISMATCH',
      traceId: 'api-header-schema',
    })
  })

  it('非标准错误体使用安全的 X-Trace-ID 且不透传其他字段', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            detail: 'postgresql://secret@internal-db',
            internal_debug: 'private',
          }),
          {
            status: 503,
            headers: {
              'Content-Type': 'application/json',
              'X-Trace-ID': 'api-header-invalid-body',
              'X-Internal-Debug': 'private-header',
            },
          },
        ),
      ),
    )

    const error = await getDemoStatus().catch((caught: unknown) => caught)

    expect(error).toMatchObject({
      code: 'DEMO_REQUEST_FAILED',
      message: '演示服务暂时无法完成请求。',
      traceId: 'api-header-invalid-body',
    })
    expect(String(error)).not.toContain('postgresql')
    expect(String(error)).not.toContain('private')
    expect(error).not.toHaveProperty('internal_debug')
  })

  it('稳定错误体的 trace_id 优先于 X-Trace-ID', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            code: 'DEMO_TRACE_NOT_FOUND',
            message: 'Trace 记录不存在',
            trace_id: 'api-body-priority',
          }),
          {
            status: 404,
            headers: {
              'Content-Type': 'application/json',
              'X-Trace-ID': 'api-header-secondary',
            },
          },
        ),
      ),
    )

    await expect(getTrace('missing')).rejects.toMatchObject({
      code: 'DEMO_TRACE_NOT_FOUND',
      traceId: 'api-body-priority',
    })
  })

  it('拒绝长度超过 128 的 X-Trace-ID', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response('{invalid-json', {
          status: 200,
          headers: { 'X-Trace-ID': 'x'.repeat(129) },
        }),
      ),
    )

    const error = await getDemoStatus().catch((caught: unknown) => caught)

    expect(error).toMatchObject({ code: 'DEMO_MALFORMED_RESPONSE' })
    expect(error).not.toHaveProperty('traceId', expect.any(String))
  })

  it('读取 JSON 期间发生 AbortError 映射为请求已停止', async () => {
    const response = {
      ok: true,
      status: 200,
      headers: new Headers(),
      json: vi.fn(async () => {
        throw new DOMException('aborted while reading body', 'AbortError')
      }),
    } as unknown as Response
    vi.stubGlobal('fetch', vi.fn(async () => response))

    await expect(getDemoStatus()).rejects.toMatchObject({
      code: 'DEMO_REQUEST_ABORTED',
      message: '已停止加载演示数据。',
    })
  })

  it.each([
    ['limitations', { limitations: Array.from({ length: 21 }, () => '限制') }],
    [
      'failed case tags',
      {
        failed_cases: [
          {
            case_id: 'case-1',
            tags: Array.from({ length: 21 }, () => 'tag'),
            metric_flags: [],
            failure_categories: [],
          },
        ],
      },
    ],
    [
      'failed case metric_flags',
      {
        failed_cases: [
          {
            case_id: 'case-1',
            tags: [],
            metric_flags: Array.from(
              { length: 21 },
              () => 'tool_selection',
            ),
            failure_categories: [],
          },
        ],
      },
    ],
    [
      'failed case failure_categories',
      {
        failed_cases: [
          {
            case_id: 'case-1',
            tags: [],
            metric_flags: [],
            failure_categories: Array.from(
              { length: 21 },
              () => 'tool_mismatch',
            ),
          },
        ],
      },
    ],
  ])('拒绝超过 Pydantic max_length=20 的 %s', async (_label, overrides) => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse(benchmarkDetailResponse(overrides))),
    )

    await expect(getBenchmark('mvp-fixture')).rejects.toMatchObject({
      code: 'DEMO_SCHEMA_MISMATCH',
    })
  })

  it('列表字符串不施加后端不存在的单项长度限制', async () => {
    const longText = 'x'.repeat(2_000)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse(
          benchmarkDetailResponse({
            failed_cases: [
              {
                case_id: 'case-1',
                tags: [longText],
                metric_flags: [],
                failure_categories: [],
              },
            ],
            limitations: [longText],
          }),
        ),
      ),
    )

    const result = await getBenchmark('mvp-fixture')

    expect(result.benchmark.failed_cases[0]?.tags[0]).toBe(longText)
    expect(result.benchmark.limitations[0]).toBe(longText)
  })
})
