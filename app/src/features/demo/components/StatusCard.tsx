import type { DemoDependencyStatus } from '../demo.types'

const names: Record<DemoDependencyStatus['name'], string> = {
  postgres: 'PostgreSQL',
  redis: 'Redis',
  minio: 'MinIO',
  vector_store: '向量证据库',
  neo4j: 'Neo4j',
}

function dependencyStatusText(item: DemoDependencyStatus) {
  if (item.ok && item.ready === false) return '服务可用、证据未就绪'
  if (item.status === 'ready') return '就绪'
  if (item.status === 'not_ready') return '未就绪'
  return '不可用'
}

export function StatusCard({ dependency }: { dependency: DemoDependencyStatus }) {
  return (
    <article className={`demo-status-card demo-status-card--${dependency.status}`}>
      <h3>{names[dependency.name]}</h3>
      <p className="demo-status-card__state">{dependencyStatusText(dependency)}</p>
      <p className="demo-status-card__technical">技术状态：{dependency.status}</p>
      {dependency.code ? <p>状态码：{dependency.code}</p> : null}
    </article>
  )
}
