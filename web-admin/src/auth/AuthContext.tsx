import { createContext, type ReactNode, useContext, useEffect, useSyncExternalStore } from 'react'
import { adminApi } from '../api/adminApi'
import { type AdminSession, getSession, setSession, subscribeSession } from './session'

interface AuthValue {
  session: AdminSession | null
  login(identifier: string, password: string): Promise<void>
  logout(): void
}

const AuthContext = createContext<AuthValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const session = useSyncExternalStore(subscribeSession, getSession)

  useEffect(() => {
    if (!session) return
    const timer = window.setTimeout(() => {
      if (getSession()?.token === session.token) setSession(null)
    }, Math.max(0, session.expiresAt - Date.now()))
    return () => window.clearTimeout(timer)
  }, [session])

  async function login(identifier: string, password: string) {
    const response = await adminApi.login(identifier, password)
    setSession({
      admin: response.admin,
      token: response.access_token,
      expiresAt: Date.now() + response.expires_in * 1000,
    })
  }

  return (
    <AuthContext.Provider value={{ session, login, logout: () => setSession(null) }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('AuthProvider is required.')
  return auth
}
