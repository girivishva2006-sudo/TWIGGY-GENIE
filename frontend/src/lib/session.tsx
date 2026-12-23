import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { account, errorText, request, session, type Profile } from './api'

type Identity = {
  profile: Profile | null
  update: (p: Profile) => void
  authenticate: (path: 'login' | 'signup', body: object) => Promise<void>
  logout: () => void
  expired: boolean
}

const IdentityContext = createContext<Identity | null>(null)
export const useSession = () => useContext(IdentityContext)!

export function SessionProvider({ children }: { children: ReactNode }) {
  const [profile, update] = useState<Profile | null>(null)
  const [expired, setExpired] = useState(false)
  const [checking, setChecking] = useState(!!session.read())
  const [error, setError] = useState('')
  const attempt = useRef(0)

  function logout() {
    attempt.current++
    session.clear()
    update(null)
    setExpired(false)
    setError('')
  }

  useEffect(() => {
    const expire = () => { logout(); setExpired(true) }
    window.addEventListener('twiggy:expired', expire)
    return () => window.removeEventListener('twiggy:expired', expire)
  }, [])

  useEffect(() => {
    const token = session.read()
    if (!checking || !token) return
    let active = true
    account<Profile>('/profile').then(p => {
      if (active && token === session.read()) update(p)
    }).catch(e => {
      if (active && session.read()) setError(errorText(e))
    }).finally(() => { if (active) setChecking(false) })
    return () => { active = false }
  }, [checking])

  useEffect(() => {
    const token = session.read()
    if (!profile || !token) return
    // Expiry is a UI hint only. The server authenticates every request.
    const { exp } = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    const check = () => {
      if (Date.now() >= exp * 1000 && token === session.read()) window.dispatchEvent(new Event('twiggy:expired'))
    }
    const timer = window.setInterval(check, 1000)
    window.addEventListener('focus', check)
    return () => { window.clearInterval(timer); window.removeEventListener('focus', check) }
  }, [profile])

  async function authenticate(path: 'login' | 'signup', body: object) {
    const current = ++attempt.current
    const { token } = await request<{ token: string }>('/auth/' + path, 'POST', body)
    const user = await request<Profile>('/profile', 'GET', undefined, token)
    if (current !== attempt.current) return
    session.save(token)
    setExpired(false)
    update(user)
  }

  if (checking) return <main role="status" className="center">Checking your session…</main>
  if (error) return <main className="center"><p role="alert">{error}</p>
    <button className="btn" onClick={() => { setError(''); setChecking(true) }}>Retry</button>
    <button onClick={logout}>Log out</button></main>
  return <IdentityContext.Provider value={{ profile, update, authenticate, logout, expired }}>
    {children}
  </IdentityContext.Provider>
}
