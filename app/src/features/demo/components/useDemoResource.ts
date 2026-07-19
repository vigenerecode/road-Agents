import { useCallback, useEffect, useMemo, useState } from 'react'

type ResourceState<T> =
  | { phase: 'loading' }
  | { phase: 'ready'; data: T }
  | { phase: 'error'; error: unknown }

type SettledResourceState<T> = Exclude<ResourceState<T>, { phase: 'loading' }>

type ResourceResult<T> = {
  request: object
  state: SettledResourceState<T>
}

export function useDemoResource<T>(loader: (signal: AbortSignal) => Promise<T>) {
  const [attempt, setAttempt] = useState(0)
  const request = useMemo(() => ({ attempt, loader }), [attempt, loader])
  const [result, setResult] = useState<ResourceResult<T> | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    let active = true
    request.loader(controller.signal).then(
      (data) =>
        active && setResult({ request, state: { phase: 'ready', data } }),
      (error) => {
        if (active && !controller.signal.aborted) {
          setResult({ request, state: { phase: 'error', error } })
        }
      },
    )
    return () => {
      active = false
      controller.abort()
    }
  }, [request])

  const retry = useCallback(() => setAttempt((value) => value + 1), [])
  const state: ResourceState<T> =
    result?.request === request ? result.state : { phase: 'loading' }
  return { state, retry }
}
