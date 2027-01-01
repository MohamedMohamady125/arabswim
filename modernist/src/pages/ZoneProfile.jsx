import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Phone, Mail, Globe, MapPin } from 'lucide-react'
import {
  getZoneProfile, getZoneMedals, getZoneRecords, getZoneStats,
  getZoneRanking, getZoneTimes, getZones,
} from '../api/zones'
import { getCountries } from '../api/core'
import { getArticles } from '../api/news'
import { getAlbums } from '../api/media'
import { getTrainingSessions } from '../api/teams'
import Flag from '../components/Flag'
import Pic from '../components/Pic'
import { PageHead, Loading, Empty, Seg } from '../components/ui'
import MedalStandings from '../components/MedalStandings'
import SocialLinks from '../components/SocialLinks'
import { FedHeroPhoto } from './CountryProfile'
import { ClubLogo, DepthTab, RecordsTab } from '../components/team/TeamWidgets'
import { PredictionTab, ProgressionTab } from '../components/team/TeamOutlook'
import { StatisticsTab, CompareTab } from './TeamDetail'
import TrainingCalendar from '../components/TrainingCalendar'
import { useAuth } from '../context/AuthContext'
import { nameInitials, mediaUrl } from '../utils'
import { ZoneModal } from './Zones'

const acr = (name) => {
  if (/[؀-ۿ]/.test(String(name || ''))) return nameInitials(name)
  const w = String(name || '').split(/\s+/).filter(Boolean)
  return (w.length === 1 ? w[0].slice(0, 3) : w.slice(0, 3).map((x) => x[0]).join('')).toUpperCase()
}

const MEDAL = { GOLD: 'var(--asw-gold)', SILVER: 'var(--asw-silver)', BRONZE: 'var(--asw-bronze)' }
const REC_TYPE_LABELS = { NATIONAL: 'National', ARAB: 'Arab', GCC: 'GCC', AFRICAN: 'African', ASIAN: 'Asian', MEDITERRANEAN: 'Mediterranean', ISLAMIC: 'Islamic', WORLD: 'World', OLYMPIC: 'Olympic' }
const REC_TYPE_ORDER = ['NATIONAL', 'ARAB', 'GCC', 'AFRICAN', 'ASIAN', 'MEDITERRANEAN', 'ISLAMIC', 'WORLD', 'OLYMPIC']
const REC_TYPE_COLORS = { NATIONAL: 'var(--color-accent-800)', ARAB: 'var(--asw-gold)', GCC: 'var(--color-accent-700)', AFRICAN: 'var(--color-accent-600)', ASIAN: 'var(--color-accent-500)', MEDITERRANEAN: 'var(--color-accent-400)', ISLAMIC: 'var(--color-accent-300)', WORLD: 'var(--color-accent-900)', OLYMPIC: 'var(--color-accent-900)' }
const list = (d) => (Array.isArray(d) ? d : d?.results || [])

function StatTile({ n, label }) {
  return (
    <div className="asw-stat3d" style={{ padding: '12px 16px', minWidth: 96 }}>
      <div style={{ fontSize: 24, fontWeight: 800, color: '#fff' }}>{n}</div>
      <div className="kicker" style={{ color: 'rgba(255,255,255,0.8)' }}>{label}</div>
    </div>
  )
}

export default function ZoneProfile() {
  const { id } = useParams()
  const { isAdmin } = useAuth()
  const [data, setData] = useState(null)
  const [medals, setMedals] = useState([])
  const [records, setRecords] = useState([])
  const [stats, setStats] = useState(null)
  const [ranking, setRanking] = useState([])
  const [times, setTimes] = useState([])
  const [articles, setArticles] = useState([])
  const [albums, setAlbums] = useState([])
  const [hasTraining, setHasTraining] = useState(false)
  const [tab, setTab] = useState('overview')
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [editing, setEditing] = useState(false)
  const [countries, setCountries] = useState([])
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let alive = true
    setLoading(true)
    Promise.allSettled([
      getZoneProfile(id), getZoneMedals(id), getZoneRecords(id), getZoneStats(id),
      getZoneRanking(id), getZoneTimes(id), getArticles({ zone: id, status: 'PUBLISHED', ordering: '-published_at' }),
      getAlbums({ zone: id }), getTrainingSessions({ zone: id }),
    ]).then(([p, m, rec, st, rk, tm, art, alb, tr]) => {
      if (!alive) return
      if (p.status === 'fulfilled') { setData(p.value.data); setFailed(false) } else { setFailed(true) }
      setMedals(m.status === 'fulfilled' ? list(m.value.data) : [])
      setRecords(rec.status === 'fulfilled' ? list(rec.value.data) : [])
      setStats(st.status === 'fulfilled' ? st.value.data : null)
      setRanking(rk.status === 'fulfilled' ? list(rk.value.data) : [])
      setTimes(tm.status === 'fulfilled' ? list(tm.value.data) : [])
      setArticles(art.status === 'fulfilled' ? list(art.value.data) : [])
      setAlbums(alb.status === 'fulfilled' ? list(alb.value.data) : [])
      setHasTraining(tr.status === 'fulfilled' ? list(tr.value.data).length > 0 : false)
    }).finally(() => alive && setLoading(false))
    if (isAdmin) getCountries().then((r) => alive && setCountries(list(r.data))).catch(() => {})
    return () => { alive = false }
  }, [id, reloadKey, isAdmin])

  const zone = data?.zone
  const clubs = data?.clubs || []
  const roster = useMemo(() => (data?.roster || []).filter((s) => !s.is_relay_team), [data])
  const meets = data?.meets || []
  const board = data?.board || []
  const trophies = zone?.trophies || []
  const counts = data?.medal_counts || { gold: 0, silver: 0, bronze: 0, total: 0 }

  const photoById = useMemo(() => {
    const m = {}; roster.forEach((s) => { if (s.photo) m[s.id] = s.photo }); return m
  }, [roster])
  const sexById = useMemo(() => {
    const m = {}; roster.forEach((s) => { if (s.sex) m[s.id] = s.sex }); return m
  }, [roster])
  const medalBoxes = useMemo(() => (data?.classification_breakdown || [])
    .map((c) => ({ name: c.name, gold: c.GOLD || 0, silver: c.SILVER || 0, bronze: c.BRONZE || 0, total: (c.GOLD || 0) + (c.SILVER || 0) + (c.BRONZE || 0) }))
    .sort((a, b) => b.total - a.total), [data])
  // Zone ranking rows carry zone_id/zone_name; adapt to the team_id/team_name
  // shape the shared Ranking / Statistics / Compare widgets expect.
  const rankingRows = useMemo(() => ranking
    .map((r) => ({ ...r, team_id: r.zone_id, team_name: r.zone_name, is_current: r.zone_id === Number(id) }))
    .filter((r) => (r.total || 0) > 0 || r.zone_id === Number(id))
    .sort((a, b) => (b.total || 0) - (a.total || 0) || (b.gold || 0) - (a.gold || 0) || (b.silver || 0) - (a.silver || 0) || String(a.team_name).localeCompare(String(b.team_name)))
    .map((r, i) => ({ ...r, rank: i + 1 })),  // the Medal Battle card reads r.rank
  [ranking, id])

  // A team-shaped view of the zone for the shared StatisticsTab / CompareTab.
  const zoneAsTeam = useMemo(() => (zone ? {
    id: zone.id, name: zone.name, logo: zone.logo, country: zone.country,
    country_detail: zone.country_detail, is_national_team: false,
  } : null), [zone])

  const tabs = useMemo(() => {
    const t = [['overview', 'Overview']]
    if (clubs.length) t.push(['clubs', 'Clubs'])
    if (roster.length) t.push(['swimmers', 'Swimmers'])
    if (meets.length) t.push(['meets', 'Meets'])
    if (records.length) t.push(['records', 'Records'])
    if (medals.length) t.push(['medals', 'Medals'])
    if (rankingRows.length) t.push(['ranking', 'Rankings'])
    if (times.length) t.push(['statistics', 'Statistics'])
    if (times.length) t.push(['progression', 'Progression'])
    if (times.length) t.push(['depth', 'Squad Depth'])
    if (rankingRows.length > 1) t.push(['compare', 'Compare'])
    if (times.length) t.push(['prediction', 'Prediction'])
    if (articles.length) t.push(['news', 'News'])
    if (albums.length) t.push(['multimedia', 'Multimedia'])
    if (hasTraining) t.push(['training', 'Training'])
    if (board.length) t.push(['board', 'Board'])
    return t
  }, [clubs.length, roster.length, meets.length, records.length, medals.length, rankingRows.length, times.length, articles.length, albums.length, hasTraining, board.length])

  useEffect(() => { if (!tabs.some(([k]) => k === tab)) setTab('overview') }, [tabs, tab])

  if (loading) return <Loading label="Loading zone" />
  if (failed || !zone) return <Empty label="Zone not found" hint="It may have been removed." />

  const website = zone.website ? (/^https?:\/\//i.test(zone.website) ? zone.website : `https://${zone.website}`) : ''

  return (
    <div className="ap-list">
      <PageHead title={zone.name} />

      {/* ===== zone header =====
          Jakob's Law: the exact club/academy hero — navy band, the crest as the
          largest element (Von Restorff), name beside it, placing facts on one
          line, contact links and socials under the name. */}
      <header className="th-hero">
        {zone.logo && !zone.banner && !roster.some((s) => s.photo) && (
          <div className="th-hero-mark" aria-hidden="true"><Pic kind="logo" round w={512} src={zone.logo} /></div>
        )}
        <FedHeroPhoto
          candidates={zone.banner ? [zone.banner] : roster.map((s) => s.photo)}
          extras={zone.banner ? [] : [...articles.map((a) => a?.cover_image), ...albums.map((a) => a?.cover)].filter(Boolean)}
        />
        <div className="th-hero-in">
          <ClubLogo src={zone.logo} name={zone.name} ring="var(--color-surface)" size={148} />
          <div className="th-hero-main">
            <div className="th-hero-kicker">Swimming zone</div>
            <h1 className="th-hero-name" style={(zone.name || '').length > 25 ? { fontSize: 'clamp(22px, 3.4vw, 34px)' } : undefined}>{zone.name}</h1>
            <div className="th-hero-meta">
              {zone.country_detail && (
                <span className="th-hero-country"><Flag code={zone.country_detail.code} name={zone.country_detail.name} />{zone.country_detail.name}</span>
              )}
              {zone.address && <span>{zone.address}</span>}
              {zone.founded_year ? <span className="asw-num">Est. {zone.founded_year}</span> : null}
            </div>
            {(website || zone.phone || zone.email) && (
              <div className="th-hero-links">
                {website && (
                  <a className="th-hero-link" target="_blank" rel="noreferrer" href={website}>
                    <Globe size={13} aria-hidden="true" />
                    {zone.website.replace(/^https?:\/\//, '').replace(/\/$/, '')}
                  </a>
                )}
                {zone.phone && (
                  <a className="th-hero-link asw-num" href={`tel:${String(zone.phone).replace(/[^+\d]/g, '')}`}>
                    <Phone size={13} aria-hidden="true" />
                    {zone.phone}
                  </a>
                )}
                {zone.email && (
                  <a className="th-hero-link" href={`mailto:${zone.email}`}>
                    <Mail size={13} aria-hidden="true" />
                    {zone.email}
                  </a>
                )}
              </div>
            )}
            <SocialLinks source={zone} name={zone.name} style={{ marginTop: 14 }} />
          </div>
          {isAdmin && (
            <button type="button" className="btn th-hero-edit" onClick={() => setEditing(true)}>Edit zone</button>
          )}
        </div>
      </header>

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

        {tab === 'records' && <div className="m-zoom team-dense"><RecordsTab records={records} photoById={photoById} sexById={sexById} typeOrder={REC_TYPE_ORDER} typeLabels={REC_TYPE_LABELS} typeColors={REC_TYPE_COLORS} kind="zone" /></div>}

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

        {tab === 'ranking' && (
          <div className="m-zoom team-dense">
            <MedalStandings
              rows={rankingRows}
              entityHeader="Zone"
              rowKey={(r) => r.team_id}
              renderPodiumChip={(r) => (
                <span style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 14, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.team_name}</span>
              )}
              renderEntity={(r) => {
                const mine = r.team_id === Number(id)
                const label = <span style={{ fontWeight: mine ? 800 : 600 }}>{r.team_name}{mine ? ' · this zone' : ''}</span>
                return mine ? label : <Link to={`/zones/${r.team_id}`} style={{ color: 'inherit', textDecoration: 'none' }}>{label}</Link>
              }}
            />
          </div>
        )}

        {tab === 'statistics' && zoneAsTeam && (
          <div className="m-zoom team-dense">
            <StatisticsTab team={zoneAsTeam} times={times} medals={medals} records={records}
              stats={stats} ranking={rankingRows} medalBoxes={medalBoxes}
              photoById={photoById} sexById={sexById} />
          </div>
        )}

        {tab === 'progression' && <ProgressionTab id={id} teamName={zone.name} basePath="/zones" />}
        {tab === 'depth' && <div className="m-zoom team-dense"><DepthTab id={id} kind="zone" basePath="/zones" /></div>}
        {tab === 'prediction' && <PredictionTab id={id} teamName={zone.name} basePath="/zones" />}

        {tab === 'compare' && zoneAsTeam && (
          <div className="m-zoom team-dense">
            <CompareTab team={zoneAsTeam} profile={data} stats={stats} records={records} ranking={rankingRows}
              noun="zone"
              fetchPeers={(country) => getZones({ country, page_size: 300 })}
              fetchOther={(oid) => Promise.allSettled([getZoneProfile(oid), getZoneStats(oid), getZoneRecords(oid)])}
              entityOf={(p) => p?.zone} />
          </div>
        )}

        {tab === 'news' && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 16 }}>
            {articles.map((a) => (
              <Link key={a.id} to={`/news/${a.id}`} style={{ border: '1px solid var(--color-neutral-300)', background: '#fff', color: 'inherit', textDecoration: 'none', display: 'flex', flexDirection: 'column' }}>
                <div style={{ height: 150, background: 'var(--color-accent-100)', overflow: 'hidden' }}>
                  {a.cover_image && <img src={mediaUrl(a.cover_image)} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} />}
                </div>
                <div style={{ padding: 12, fontWeight: 700, fontSize: 14, color: 'var(--color-accent-800)' }}>{a.title}</div>
              </Link>
            ))}
          </div>
        )}

        {tab === 'multimedia' && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: 16 }}>
            {albums.map((al) => (
              <Link key={al.id} to={`/media/albums/${al.id}`} style={{ border: '1px solid var(--color-neutral-300)', background: '#fff', color: 'inherit', textDecoration: 'none', display: 'flex', flexDirection: 'column' }}>
                <div style={{ height: 150, background: 'var(--color-accent-100)', overflow: 'hidden' }}>
                  {al.cover && <img src={mediaUrl(al.cover)} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} />}
                </div>
                <div style={{ padding: 12, fontWeight: 700, fontSize: 14, color: 'var(--color-accent-800)' }}>{al.title}</div>
              </Link>
            ))}
          </div>
        )}

        {tab === 'training' && <TrainingCalendar zoneId={Number(id)} canEdit={false} />}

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
