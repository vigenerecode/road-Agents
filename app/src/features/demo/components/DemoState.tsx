type DemoStateProps = {
  kind: 'loading' | 'empty' | 'error' | 'disabled'
  title: string
  message?: string
  traceId?: string
  onRetry?: () => void
}

export function DemoState({ kind, title, message, traceId, onRetry }: DemoStateProps) {
  const role = kind === 'error' ? 'alert' : kind === 'loading' || kind === 'disabled' ? 'status' : undefined
  return (
    <section
      className={`demo-state demo-state--${kind}`}
      role={role}
      aria-live={kind === 'loading' || kind === 'disabled' ? 'polite' : undefined}
      aria-busy={kind === 'loading' ? true : undefined}
    >
      <h1>{title}</h1>
      {message ? <p>{message}</p> : null}
      {traceId ? <p className="demo-id">API 请求编号：{traceId}</p> : null}
      {onRetry ? (
        <button type="button" className="demo-action" onClick={onRetry}>
          重新加载
        </button>
      ) : null}
    </section>
  )
}
