import type { CapabilityItem, CapabilityStatus } from '../demo.types'

const statusLabels: Record<CapabilityStatus, string> = {
  available: '可用',
  degraded: '降级可用',
  unavailable: '不可用',
  not_exposed: '未开放',
  planned: '规划中',
}

export function CapabilityMatrix({ capabilities }: { capabilities: CapabilityItem[] }) {
  if (capabilities.length === 0) return <p className="demo-empty-copy">暂无能力信息</p>
  return (
    <ul className="demo-capability-matrix" aria-label="能力矩阵列表">
      {capabilities.map((capability) => (
        <li key={capability.key} className={`demo-capability demo-capability--${capability.status}`}>
          <div>
            <h3>{capability.label}</h3>
            <p>{capability.description}</p>
          </div>
          <span className="demo-status-label">{statusLabels[capability.status]}</span>
        </li>
      ))}
    </ul>
  )
}
