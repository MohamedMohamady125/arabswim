import { useEffect } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom'
import { Home, Trophy, BarChart3, Users, Menu } from 'lucide-react'

import { useAuth } from '../context/AuthContext'
import { useFeatures } from '../context/FeaturesContext'
import { useNav, SearchBox } from '../components/Layout'
import { platform } from './platform'

// The five primary destinations. Home and More are always present; the three
// content tabs drop out only if a launch toggle explicitly hides them for a
// non-admin (Hick's Law — a short, stable bar). "Meets" = /championships, which
// has no toggle and is always on.
const TABS = [
  { to: '/', label: 'Home', icon: Home, end: true },
  { to: '/championships', label: 'Meets', icon: Trophy },
  { to: '/rankings', label: 'Rankings', icon: BarChart3, feature: 'rankings' },
  { to: '/swimmers', label: 'Swimmers', icon: Users, feature: 'swimmers' },
  { to: '/more', label: 'More', icon: Menu },
]

const ROOT_PATHS = new Set(TABS.map((t) => t.to))

export function MobileTabBar() {
  const { isAdmin } = useAuth()
  const { features } = useFeatures()
  const navigate = useNavigate()
  const location = useLocation()

  const tabs = TABS.filter((t) => !t.feature || isAdmin || features[t.feature] !== false)

  // Android hardware back: step through history, and at a root tab background
  // the app instead of leaving a blank WebView.
  useEffect(() => {
    if (platform !== 'android') return undefined
    let remove = () => {}
    let cancelled = false
    import('@capacitor/app').then(({ App }) => {
      if (cancelled) return
      App.addListener('backButton', ({ canGoBack }) => {
        if (ROOT_PATHS.has(window.location.pathname) || !canGoBack) {
          App.minimizeApp()
        } else {
          navigate(-1)
        }
      }).then((handle) => { remove = () => handle.remove() })
    })
    return () => { cancelled = true; remove() }
  }, [navigate])

  return (
    <nav className="asw-tabbar" aria-label="Primary" key={location.pathname.split('/')[1] || 'home'}>
      {tabs.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          className={({ isActive }) => 'asw-tab' + (isActive ? ' active' : '')}
        >
          <Icon size={22} aria-hidden="true" strokeWidth={2} />
          <span>{label}</span>
        </NavLink>
      ))}
    </nav>
  )
}

// The "More" screen: full grouped navigation (feature-filtered, same data as
// the web header/footer) plus account actions and search — everything the
// bottom bar's five tabs don't cover.
export function MoreScreen() {
  const nav = useNav()
  const navigate = useNavigate()
  const { isAuthed, isAdmin, user, logout } = useAuth()

  return (
    <div className="container asw-more">
      <h1 style={{ fontFamily: 'var(--font-heading)', fontSize: 24, margin: '8px 0 16px' }}>More</h1>

      <div style={{ marginBottom: 20 }}>
        <SearchBox compact />
      </div>

      {/* Account */}
      <div className="asw-more-account rule-b" style={{ paddingBottom: 16, marginBottom: 16 }}>
        {isAuthed ? (
          <>
            <div className="kicker" style={{ marginBottom: 8 }}>{isAdmin ? 'Admin' : user?.username || 'Account'}</div>
            <div className="asw-more-links">
              {isAdmin && <Link to="/admin">Dashboard</Link>}
              {isAdmin && <Link to="/import">Import data</Link>}
              {isAdmin && <Link to="/reports">Reports</Link>}
              {user?.role === 'ATHLETE' && user?.swimmer && <Link to={`/swimmers/${user.swimmer}`}>My profile</Link>}
              {user?.role === 'CLUB' && user?.team && <Link to={`/teams/${user.team}`}>{user.team_is_academy ? 'My academy' : 'My club'}</Link>}
              {user?.role === 'ACADEMY' && user?.academy && <Link to={`/academies/${user.academy}`}>My academy</Link>}
              {user?.role === 'FEDERATION' && user?.country && <Link to={`/countries/${user.country}`}>My federation</Link>}
            </div>
            <button
              className="btn btn-secondary"
              style={{ marginTop: 12 }}
              onClick={() => { logout(); navigate('/') }}
            >
              Sign out
            </button>
          </>
        ) : (
          <Link to="/login" className="btn btn-primary" style={{ display: 'inline-flex', alignItems: 'center', height: 44, textDecoration: 'none' }}>Sign in</Link>
        )}
      </div>

      {/* Full section list */}
      <div className="asw-more-groups">
        {nav.map((group) => (
          <div key={group.label} className="asw-more-group">
            <div className="kicker" style={{ marginBottom: 6 }}>{group.label}</div>
            <div className="asw-more-links">
              {group.links.map(([label, to]) => (
                <NavLink key={to} to={to}>{label}</NavLink>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
