import type { TraceStatus } from '../demo.types'

const traceStatusLabels: Record<TraceStatus, string> = {
  ok: '成功',
  failed: '失败',
  timeout: '超时',
  rejected: '已拒绝',
  skipped: '已跳过',
}

export function formatTraceStatus(status: TraceStatus): string {
  return `${traceStatusLabels[status]}（${status}）`
}
