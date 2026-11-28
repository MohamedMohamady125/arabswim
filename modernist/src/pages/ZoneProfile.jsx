import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Phone, Mail, Globe, AtSign, MapPin, Pencil } from 'lucide-react'
import { getZoneProfile, getZoneMedals } from '../api/zones'
import { getCountries } from '../api/core'
import Flag from '../components/Flag'
import Pic from '../components/Pic'
import { PageHead, Loading, Empty, Seg } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { nameInitials } from '../utils'
import { ZoneModal } from './Zones'

const acr = (name) => {
  if (/[؀-ۿ]/.test(String(name || ''))) return nameInitials(name)
  const w = String(name || '').split(/\s+/).filter(Boolean)
  return (w.length === 1 ? w[0].slice(0, 3) : w.slice(0, 3).map((x) => x[0]).join('')).toUpperCase()
}

const MEDAL = { GOLD: 'var(--asw-gold)', SILVER: 'var(--asw-silver)', BRONZE: 'var(--asw-bronze)' }

function Contact({ href, icon: Icon, label }) {
  if (!href) return null
  return (
    <a href={href} target="_blank" rel="noreferrer" title={label} aria-label={label}
      style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', width: 34, height: 34, border: '1px solid var(--color-divider)', color: 'var(--color-text)' }}>
      <Icon size={14} />
    </a>
  )
}

function StatTile({ n, label }) {
  return (
    <div style={{ border: '1px solid var(--color-neutral-300)', padding: '12px 16px', minWidth: 96, background: '#fff' }}>
      <div style={{ fontSize: 24, fontWeight: 800, color: 'var(--color-accent-800)' }}>{n}</div>
      <div className="kicker">{label}</div>
    </div>
  )
}

export default function ZoneProfile() {
  const { id } = useParams()
  const { isAdmin } = useAuth()
  const [data, setData] = useState(null)
  const [medals, setMedals] = useState([])
  const [tab, setTab] = useState('overview')
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [editing, setEditing] = useState(false)
  const [countries, setCountries] = useState([])
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let alive = true
    setLoading(true)
    Promise.allSettled([getZoneProfile(id), getZoneMedals(id)])
      .then(([p, m]) => {
        if (!alive) return
        if (p.status === 'fulfilled') { setData(p.value.data); setFailed(false) } else { setFailed(true) }
        setMedals(m.status === 'fulfilled' ? (Array.isArray(m.value.data) ? m.value.data : []) : [])
      })
      .finally(() => alive && setLoading(false))
    if (isAdmin) getCountries().then((r) => alive && setCountries(Array.isArray(r.data) ? r.data : r.data?.results || [])).catch(() => {})
    return () => { alive = false }
  }, [id, reloadKey, isAdmin])

  const zone = data?.zone
  const clubs = data?.clubs || []
  const roster = data?.roster || []
  const meets = data?.meets || []
  const board = data?.board || []
  const trophies = zone?.trophies || []
  const counts = data?.medal_counts || { gold: 0, silver: 0, bronze: 0, total: 0 }

  // Hide tabs with no data (Prägnanz: nothing empty on screen)
  const tabs = useMemo(() => {
    const t = [['overview', 'Overview']]
    if (clubs.length) t.push(['clubs', 'Clubs'])
    if (roster.length) t.push(['swimmers', 'Swimmers'])
    if (meets.length) t.push(['meets', 'Meets'])
    if (medals.length) t.push(['medals', 'Medals'])
    if (board.length) t.push(['board', 'Board'])
    return t
  }, [clubs.length, roster.length, meets.length, medals.length, board.length])

  useEffect(() => { if (!tabs.some(([k]) => k === tab)) setTab('overview') }, [tabs, tab])

  if (loading) return <Loading label="Loading zone" />
  if (failed || !zone) return <Empty label="Zone not found" hint="It may have been removed." />

  const website = zone.website ? (/^https?:\/\//i.test(zone.website) ? zone.website : `https://${zone.website}`) : ''
  const ig = zone.instagram_url ? (/^https?:\/\//i.test(zone.instagram_url) ? zone.instagram_url : `https://instagram.com/${String(zone.instagram_url).replace(/^@/, '')}`) : ''

  return (
    <div className="ap-list">
      <PageHead title={zone.name} />

      {/* Hero */}
      <div style={{ position: 'relative' }}>
        <div style={{ height: 160, background: 'var(--color-accent-100)', overflow: 'hidden' }}>
          {zone.banner && <Pic kind="banner" w={1200} src={zone.banner} />}
        </div>
        <div className="pad" style={{ display: 'flex', alignItems: 'flex-end', gap: 16, marginTop: -44 }}>
          <span style={{ width: 88, height: 88, borderRadius: '50%', overflow: 'hidden', flexShrink: 0, border: '3px solid #fff', background: 'var(--color-accent-100)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <Pic kind="logo" round w={176} src={zone.logo} fallback={<span className="ap-initials-fill" style={{ fontSize: 24 }}>{acr(zone.name)}</span>} />
          </span>
          <div style={{ flex: 1, minWidth: 0, paddingBottom: 6 }}>
            <div style={{ fontSize: 22, fontWeight: 800, color: 'var(--color-accent-800)' }}>{zone.name}</div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4, fontSize: 13, color: 'var(--color-neutral-800)' }}>
              {zone.country_detail && <Flag code={zone.country_detail.code} name={zone.country_detail.name} />}
              <span>{[zone.country_detail?.name, zone.founded_year ? `est. ${zone.founded_year}` : null].filter(Boolean).join(' · ')}</span>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 6, paddingBottom: 6 }}>
            <Contact href={zone.phone ? `tel:${zone.phone}` : ''} icon={Phone} label="Phone" />
            <Contact href={zone.email ? `mailto:${zone.email}` : ''} icon={Mail} label="Email" />
            <Contact href={website} icon={Globe} label="Website" />
            <Contact href={ig} icon={AtSign} label="Instagram" />
            {isAdmin && <button className="btn btn-secondary" style={{ fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 4 }} onClick={() => setEditing(true)}><Pencil size={13} /> Edit</button>}
          </div>
        </div>
      </div>

      <div className="pad" style={{ marginTop: 8 }}>
        <Seg tabs options={tabs.map(([v, l]) => ({ value: v, label: l }))} value={tab} onChange={setTab} />
      </div>

      <div className="pad">
        {tab === 'overview' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              <StatTile n={clubs.length} label="Clubs" />
              <StatTile n={roster.length} label="Swimmers" />
              <StatTile n={meets.length} label="Meets" />
              <StatTile n={counts.total} label="Medals" />
            </div>
            {zone.address && <div style={{ display: 'flex', gap: 6, fontSize: 14 }}><MapPin size={15} style={{ flex: 'none', marginTop: 2 }} /> {zone.address}</div>}
            {zone.description && <p style={{ fontSize: 14, lineHeight: 1.6, maxWidth: 680 }}>{zone.description}</p>}
            {trophies.length > 0 && (
              <div>
                <div className="kicker" style={{ marginBottom: 8 }}>Honours</div>
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: 14, lineHeight: 1.8 }}>
                  {trophies.map((t) => <li key={t.id}>{t.name} <span className="text-muted">({t.year})</span></li>)}
                </ul>
              </div>
            )}
          </div>
        )}

        {tab === 'clubs' && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: 14 }}>
            {clubs.map((c) => (
              <Link key={c.id} to={`/teams/${c.id}`} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: 14, border: '1px solid var(--color-neutral-300)', background: '#fff', color: 'inherit', textDecoration: 'none' }}>
                <span style={{ width: 44, height: 44, borderRadius: '50%', overflow: 'hidden', flexShrink: 0, background: 'var(--color-accent-100)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  <Pic kind="logo" round w={88} src={c.logo} fallback={<span className="ap-initials-fill" style={{ fontSize: 13 }}>{acr(c.name)}</span>} />
                </span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 700, fontSize: 13, color: 'var(--color-accent-800)' }}>{c.name}</div>
                  {c.swimmers_count > 0 && <div className="text-muted" style={{ fontSize: 12 }}>{c.swimmers_count} swimmer{c.swimmers_count === 1 ? '' : 's'}</div>}
                </div>
              </Link>
            ))}
          </div>
        )}

        {tab === 'swimmers' && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: 14 }}>
            {roster.map((s) => (
              <Link key={s.id} to={`/swimmers/${s.id}`} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: 12, border: '1px solid var(--color-neutral-300)', background: '#fff', color: 'inherit', textDecoration: 'none' }}>
                <span style={{ width: 40, height: 40, borderRadius: '50%', overflow: 'hidden', flexShrink: 0, background: 'var(--color-accent-100)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  <Pic kind="swimmer" round w={80} src={s.photo} fallback={<span className="ap-initials-fill" style={{ fontSize: 12 }}>{acr(s.name)}</span>} />
                </span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 700, fontSize: 13, color: 'var(--color-accent-800)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{s.name}</div>
                  <div className="text-muted" style={{ fontSize: 12 }}>{s.club}</div>
                </div>
              </Link>
            ))}
          </div>
        )}

        {tab === 'meets' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {meets.map((m) => (
              <Link key={m.id} to={`/meets/${m.id}`} style={{ display: 'flex', justifyContent: 'space-between', gap: 12, padding: '12px 16px', border: '1px solid var(--color-neutral-300)', background: '#fff', color: 'inherit', textDecoration: 'none' }}>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 700, fontSize: 14, color: 'var(--color-accent-800)' }}>{m.name}</div>
                  <div className="text-muted" style={{ fontSize: 12 }}>{[m.date, m.location].filter(Boolean).join(' · ')}</div>
                </div>
                <span className="tag tag-neutral" style={{ flex: 'none' }}>{m.pool}</span>
              </Link>
            ))}
          </div>
        )}

        {tab === 'medals' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              {[['gold', 'Gold'], ['silver', 'Silver'], ['bronze', 'Bronze']].map(([k, l]) => (
                <div key={k} style={{ border: '1px solid var(--color-neutral-300)', padding: '12px 16px', minWidth: 90, background: '#fff' }}>
                  <div style={{ fontSize: 24, fontWeight: 800, color: MEDAL[k.toUpperCase()] }}>{counts[k]}</div>
                  <div className="kicker">{l}</div>
                </div>
              ))}
            </div>
            <div style={{ overflowX: 'auto' }}>
              <table className="tbl" style={{ width: '100%', fontSize: 13 }}>
                <thead><tr><th>Medal</th><th>Swimmer</th><th>Event</th><th>Meet</th></tr></thead>
                <tbody>
                  {medals.map((m) => (
                    <tr key={m.id}>
                      <td><span style={{ color: MEDAL[m.medal_type], fontWeight: 700 }}>●</span></td>
                      <td><Link to={`/swimmers/${m.swimmer_id}`}>{m.swimmer_name}</Link></td>
                      <td>{m.event_name}</td>
                      <td><Link to={`/meets/${m.championship_id}`}>{m.championship_name}</Link></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === 'board' && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: 14 }}>
            {board.map((b) => (
              <div key={b.id} style={{ display: 'flex', gap: 12, padding: 14, border: '1px solid var(--color-neutral-300)', background: '#fff' }}>
                <span style={{ width: 48, height: 48, borderRadius: '50%', overflow: 'hidden', flexShrink: 0, background: 'var(--color-accent-100)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  <Pic kind="logo" round w={96} src={b.photo} fallback={<span className="ap-initials-fill" style={{ fontSize: 14 }}>{acr(b.name)}</span>} />
                </span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 700, fontSize: 13, color: 'var(--color-accent-800)' }}>{b.name}</div>
                  {b.role && <div className="text-muted" style={{ fontSize: 12 }}>{b.role}</div>}
                  {b.bio && <div style={{ fontSize: 12, marginTop: 4, lineHeight: 1.5 }}>{b.bio}</div>}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {editing && (
        <ZoneModal zone={zone} countries={countries} onClose={() => setEditing(false)}
          onSaved={() => { setEditing(false); setReloadKey((k) => k + 1) }} />
      )}
    </div>
  )
}
