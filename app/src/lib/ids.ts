const ANONYMOUS_USER_ID_KEY = 'gongda-medical-anonymous-user-id'
const ANONYMOUS_USER_ID_PATTERN =
  /^anonymous-[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

type IdStorage = Pick<Storage, 'getItem' | 'setItem'>

export function getAnonymousUserId(storage: IdStorage = sessionStorage): string {
  let storedId: string | null
  try {
    storedId = storage.getItem(ANONYMOUS_USER_ID_KEY)
  } catch {
    return `anonymous-${crypto.randomUUID()}`
  }

  if (storedId && ANONYMOUS_USER_ID_PATTERN.test(storedId)) {
    return storedId
  }

  const anonymousUserId = `anonymous-${crypto.randomUUID()}`
  try {
    storage.setItem(ANONYMOUS_USER_ID_KEY, anonymousUserId)
  } catch {
    // Storage may be blocked; the component still keeps this ID in memory.
  }
  return anonymousUserId
}

export function createSessionId(): string {
  return `consultation-${crypto.randomUUID()}`
}
