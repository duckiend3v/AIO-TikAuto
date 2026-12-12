export interface AdminIdentity {
  id: string
  username: string
  role: 'admin'
}

export interface AdminSession {
  admin: AdminIdentity
  token: string
  expiresAt: number
}

const storageKey = 'aio-tikauto.admin.session'
const listeners = new Set<() => void>()

function restoreSession(): AdminSession | null {
  try {
    const session = JSON.parse(sessionStorage.getItem(storageKey) ?? 'null')
    if (
      typeof session?.token === 'string' && session.token &&
      typeof session?.admin?.id === 'string' &&
      typeof session.admin.username === 'string' && session.admin.role === 'admin' &&
      Number.isFinite(session.expiresAt) && session.expiresAt > Date.now()
    ) {
      return session
    }
    sessionStorage.removeItem(storageKey)
  } catch {
    // Storage may be unavailable or contain invalid JSON.
  }
  return null
}

let currentSession = restoreSession()

export function getSession() {
  return currentSession
}

export function setSession(session: AdminSession | null) {
  currentSession = session
  try {
    if (session) sessionStorage.setItem(storageKey, JSON.stringify(session))
    else sessionStorage.removeItem(storageKey)
  } catch {
    // The session can still be used in memory until the tab reloads.
  }
  listeners.forEach((listener) => listener())
}

export function subscribeSession(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
