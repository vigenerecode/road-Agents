import type { TraceEvent } from '../demo.types'
import { formatTraceStatus } from './demoLabels'

const nodeLabels: Record<TraceEvent['node'], string> = {
  runner_start: '运行开始',
  run: 'Agent 运行',
  decide: '决策步骤',
  evidence_critic: '证据审查',
  final_answer: '结果整理',
  tool_call: '工具调用',
  max_steps: '达到步骤上限',
  unknown: '未知步骤',
}

export function TraceTimeline({ events }: { events: TraceEvent[] }) {
  const ordered = [...events].sort((left, right) => left.step - right.step)
  if (ordered.length === 0) return <p className="demo-empty-copy">此 Trace 没有可展示事件</p>
  return (
    <ol className="demo-trace-timeline" aria-label="Trace 执行时间线">
      {ordered.map((event, index) => (
        <li key={`${event.step}-${event.node}-${index}`}>
          <article>
            <header>
              <span>步骤 {event.step}</span>
              <h3>{nodeLabels[event.node]}</h3>
              <span>{formatTraceStatus(event.status)}</span>
            </header>
            <p>技术节点：{event.node}</p>
            {event.tool_name ? <p>工具：{event.tool_name}</p> : null}
            {event.latency_ms !== null ? <p>耗时：{event.latency_ms} ms</p> : null}
            {event.retry_count > 0 ? <p>重试 {event.retry_count} 次</p> : null}
            {event.fallback_from ? <p>从 {event.fallback_from} 降级</p> : null}
            {event.evidence_count !== null ? <p>证据 {event.evidence_count} 条</p> : null}
            {event.event_code ? <p>事件码：{event.event_code}</p> : null}
            {event.error_type ? <p>错误类别：{event.error_type}</p> : null}
          </article>
        </li>
      ))}
    </ol>
  )
}
