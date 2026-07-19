import { DemoServiceError } from '../demo.errors'

export type DemoErrorContext = 'overview' | 'health' | 'trace' | 'benchmark'

export function describeDemoError(error: unknown, context: DemoErrorContext) {
  if (!(error instanceof DemoServiceError)) {
    return {
      kind: 'error' as const,
      title: '演示服务暂不可用',
      message: '请稍后重试。',
      traceId: undefined,
    }
  }
  if (error.code === 'DEMO_DISABLED') {
    return {
      kind: 'disabled' as const,
      title: '演示服务未启用',
      message: '请在可信本地环境启用只读 Demo API 后重试。',
      traceId: error.traceId,
    }
  }
  if (error.code === 'DEMO_NETWORK_ERROR') {
    return {
      kind: 'error' as const,
      title: '无法连接演示服务',
      message: '请检查本地 API 是否已启动。',
      traceId: error.traceId,
    }
  }
  if (error.code === 'DEMO_TRACE_NOT_FOUND') {
    return {
      kind: 'error' as const,
      title: 'Trace 记录不存在',
      message: '该记录可能已移除或编号无效。',
      traceId: error.traceId,
    }
  }
  if (error.code === 'DEMO_BENCHMARK_NOT_FOUND') {
    return {
      kind: 'error' as const,
      title: 'Benchmark 记录不存在',
      message: '该报告可能已移除或编号无效。',
      traceId: error.traceId,
    }
  }
  const malformed = [
    'DEMO_SCHEMA_MISMATCH',
    'DEMO_MALFORMED_RESPONSE',
    'DEMO_TRACE_MALFORMED',
    'DEMO_BENCHMARK_MALFORMED',
  ].includes(error.code)
  if (malformed) {
    const title =
      context === 'trace'
        ? 'Trace 数据格式异常'
        : context === 'benchmark'
          ? 'Benchmark 数据格式异常'
          : '演示数据格式异常'
    return {
      kind: 'error' as const,
      title,
      message: '服务返回的数据未通过安全契约校验。',
      traceId: error.traceId,
    }
  }
  return {
    kind: 'error' as const,
    title: '演示服务暂不可用',
    message: error.message,
    traceId: error.traceId,
  }
}
