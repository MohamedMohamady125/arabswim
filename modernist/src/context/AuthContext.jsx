import { createContext, useContext, useEffect, useState } from 'react'
import { getMe } from '../api/core'
import { getToken, setTokens, clearTokens } from '../native/storage'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [token, setToken] = useState(getToken())
  const [user, setUser] = useState(null)
  const [authLoading, setAuthLoading] = useState(!!getToken())

  useEffect(() => {
    if (!token) {
      setUser(null)
      setAuthLoading(false)
      return
    }
    let alive = true
    setAuthLoading(true)
    getMe()
      .then((res) => { if (alive) setUser(res.data) })
      .catch(() => { if (alive) setUser(null) })
      .finally(() => { if (alive) setAuthLoading(false) })
    return () => { alive = false }
  }, [token])

  const login = (accessToken, refreshToken) => {
    // Cache is updated synchronously inside setTokens; persistence (Preferences
    // on native, localStorage on web) resolves in the background.
    setTokens(accessToken, refreshToken)
    setToken(accessToken)
  }

  const logout = () => {
    clearTokens()
    setToken(null)
    setUser(null)
    try { sessionStorage.removeItem('asw_visitor_view') } catch { /* private mode */ }
  }

  const refreshUser = async () => {
    try {
      const res = await getMe()
      setUser(res.data)
      return res.data
    } catch {
      return null
    }
  }

  // "View as visitor": an admin sees the site exactly as a visitor does (no
  // admin bar, no edit buttons, hidden sections hidden) while staying signed
  // in. `realAdmin` is the account's true role — only the pre-launch lock and
  // the "back to admin" control read it.
  const realAdmin = user?.role === 'ADMIN'
  const [visitorView, setVisitorViewState] = useState(() => {
    try { return sessionStorage.getItem('asw_visitor_view') === '1' } catch { return false }
  })
  const setVisitorView = (on) => {
    try { on ? sessionStorage.setItem('asw_visitor_view', '1') : sessionStorage.removeItem('asw_visitor_view') } catch { /* private mode */ }
    setVisitorViewState(!!on)
  }
  const asVisitor = realAdmin && visitorView
  const isAdmin = realAdmin && !visitorView
  const managesTeam = (team) => {
    if (!user || !team) return false
    if (isAdmin) return true
    if (user.role === 'CLUB') return user.team === team.id
    if (user.role === 'FEDERATION') return !!team.is_national_team && team.country === user.country
    return false
  }

  return (
    <AuthContext.Provider
      value={{
        token,
        user,
        authLoading,
        isAuthed: !!token,
        isAdmin,
        realAdmin,
        visitorView: asVisitor,
        setVisitorView,
        mySwimmerId: user?.swimmer ?? null,
        managesTeam,
        refreshUser,
        login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
