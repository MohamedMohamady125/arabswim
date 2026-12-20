import { Link } from 'react-router-dom'
import {
  Globe, Users, Shield, Waves, ClipboardList, Medal as MedalIcon, Trophy,
  TrendingUp, CheckCircle2, Flag as FlagIcon, Award, Timer,
} from 'lucide-react'
import Flag from './Flag'
import { Empty } from './ui'
import MedalStandings from './MedalStandings'
import Pic from './Pic'
import { formatNumber, formatPoints, nameInitials } from '../utils'

const NAVY = 'var(--color-accent)'
const NAVY_DARK = 'var(--color-accent-800)'
const BLUE = 'var(--color-accent-2)'
const GOLD = 'var(--asw-gold)'
const BRONZE = 'var(--asw-bronze)'

/* ── Tiny chart primitives (flat SVG/CSS, site palette) ─────────────── */

function VBars({ data, color = NAVY, height = 140 }) {
  const max = Math.max(...data.map((d) => d.value), 1)
  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 8 }}>
      {data.map((d, i) => (
        <div key={i} style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4 }}>
          <span className="asw-num" style={{ fontSize: 11, fontWeight: 800, color: NAVY_DARK }}>{d.value}</span>
          <div style={{ width: '100%', maxWidth: 26, height: Math.max(3, Math.round((d.value / max) * height)), background: d.color || color }} />
          <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-neutral-700)', textAlign: 'center', lineHeight: 1.25, overflowWrap: 'anywhere' }}>{d.label}</span>
        </div>
      ))}
    </div>
  )
}

function Donut({ segments, size = 156, thickness = 27, centerTop, centerBot }) {
  const total = segments.reduce((s, x) => s + x.value, 0) || 1
  const r = (size - thickness) / 2
  const C = 2 * Math.PI * r
  let acc = 0
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img"
      aria-label={`${centerTop ?? ''} ${centerBot || ''} — ${segments.map((s) => `${s.label}: ${s.value}`).join(', ')}`.trim()}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--color-neutral-100)" strokeWidth={thickness} />
      {segments.map((s, i) => {
        const frac = s.value / total
        const el = (
          <circle key={i} cx={size / 2} cy={size / 2} r={r} fill="none" stroke={s.color}
            strokeWidth={thickness} strokeDasharray={`${frac * C} ${C}`}
            strokeDashoffset={-acc * C} transform={`rotate(-90 ${size / 2} ${size / 2})`}>
            <title>{`${s.label}: ${s.value}`}</title>
          </circle>
        )
        acc += frac
        return el
      })}
      <text x="50%" y={centerBot ? '48%' : '54%'} textAnchor="middle"
        style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 24, fill: 'var(--color-accent-800)' }}>{centerTop}</text>
      {centerBot && (
        <text x="50%" y="61%" textAnchor="middle"
          /* legibility: 10.5px floor; tracking tightened so the label still fits inside the ring */
          style={{ fontWeight: 700, fontSize: 11, letterSpacing: '0.02em', fill: 'var(--color-neutral-700)' }}>{centerBot}</text>
      )}
    </svg>
  )
}

function LineChart({ points, color = NAVY }) {
  const W = 340; const H = 150; const padX = 26; const padT = 24; const padB = 26
  const vals = points.map((p) => p.value)
  const min = Math.min(...vals); const max = Math.max(...vals)
  const span = (max - min) || 1
  const x = (i) => padX + (i * (W - 2 * padX)) / Math.max(points.length - 1, 1)
  const y = (v) => padT + (1 - (v - min) / span) * (H - padT - padB)
  const path = points.map((p, i) => `${x(i)},${y(p.value)}`).join(' ')
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto', display: 'block' }} role="img"
      aria-label={points.map((p) => `${p.label}: ${p.value}`).join(', ')}>
      <polyline points={`${x(0)},${H - padB + 4} ${path} ${x(points.length - 1)},${H - padB + 4}`}
        fill="color-mix(in srgb, var(--color-accent) 8%, transparent)" stroke="none" />
      <polyline points={path} fill="none" stroke={color} strokeWidth="2.5" />
      {points.map((p, i) => (
        <g key={i}>
          <circle cx={x(i)} cy={y(p.value)} r="3.5" fill={color} />
          <text x={x(i)} y={y(p.value) - 8} textAnchor="middle"
            style={{ fontWeight: 800, fontSize: 11, fill: 'var(--color-accent-800)' }}>{p.value}</text>
          <text x={x(i)} y={H - 8} textAnchor="middle"
            style={{ fontWeight: 600, fontSize: 11, fill: 'var(--color-neutral-700)' }}>{p.label}</text>
        </g>
      ))}
    </svg>
  )
}

/* `wide`: rows whose label is a name + an event (Top 5) — the label column
   takes half the card and wraps onto a second line instead of being cut. */
function HBars({ rows, color = NAVY, wide = false }) {
  const max = Math.max(...rows.map((r) => r.value), 1)
  return (
    <div style={{ display: 'grid', gap: wide ? 10 : 8 }}>
      {rows.map((r, i) => (
        <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {wide ? (
            <span className="am-hbar-label">
              <span>{r.label}</span>
              {r.sub && <span className="am-hbar-sub">{r.sub}</span>}
            </span>
          ) : (
            <span style={{ width: 150, flex: 'none', fontSize: 11, fontWeight: 600, color: 'var(--color-text)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={r.label}>{r.label}</span>
          )}
          <div style={{ flex: 1, background: 'var(--color-neutral-100)' }}>
            <div style={{ width: `${Math.max((r.value / max) * 100, 2)}%`, height: 14, background: r.color || color }} />
          </div>
          <span className="asw-num" style={{ width: wide ? 'auto' : 34, flex: 'none', textAlign: 'right', fontSize: 12, fontWeight: 800, color: NAVY_DARK }}>{r.shown ?? r.value}</span>
        </div>
      ))}
    </div>
  )
}

function MedalStack({ rows, wide = false }) {
  const max = Math.max(...rows.map((r) => r.total), 1)
  return (
    <div style={{ display: 'grid', gap: 8 }}>
      {rows.map((r) => (
        <div key={r.code || r.name} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span title={r.name} style={{ width: wide ? 96 : 34, flex: 'none', fontSize: 11, fontWeight: 800, color: NAVY_DARK, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.code || r.name}</span>
          <div style={{ flex: 1, display: 'flex', height: 15 }}>
            <div style={{ display: 'flex', width: `${(r.total / max) * 100}%`, minWidth: 8 }}>
              {/* contrast (WCAG AA): white 11px numerals on the silver bar failed — silver segment is the pale neutral with navy numerals */}
              {[['gold', GOLD, 'var(--color-neutral-900)'], ['silver', 'var(--color-neutral-400)', NAVY_DARK], ['bronze', BRONZE, '#fff']].map(([k, bg, fg]) => (
                r[k] > 0 ? (
                  <div key={k} title={`${k}: ${r[k]}`}
                    style={{ flex: r[k], background: bg, display: 'flex', alignItems: 'center', justifyContent: 'center', minWidth: 0, overflow: 'hidden' }}>
                    <span style={{ fontSize: 11, lineHeight: 1, fontWeight: 800, color: fg }}>{r[k]}</span>
                  </div>
                ) : null
              ))}
            </div>
          </div>
          <span className="asw-num" style={{ width: 30, flex: 'none', textAlign: 'right', fontSize: 12, fontWeight: 800, color: NAVY_DARK }}>{r.total}</span>
        </div>
      ))}
    </div>
  )
}

/* Records per country (or club), split by level — a bar says WHICH records:
   "TUN  3 Arab · 2 National", in the order the meet's level sets. */
const LEVEL_FILL = {
  ARAB: [NAVY_DARK, '#fff'], GCC: ['var(--color-accent-500)', '#fff'], NATIONAL: ['var(--color-accent-300)', NAVY_DARK],
}
function RecordStack({ rows, levels }) {
  const keys = levels.map((l) => l.type).filter((t) => LEVEL_FILL[t])
  // older payloads carry a bare count per country
  const split = rows.some((r) => keys.some((k) => r[k.toLowerCase()] != null))
  if (!split) return <HBars rows={rows.map((r) => ({ label: r.code || r.name, value: r.count }))} color="var(--color-accent-500)" />
  const max = Math.max(...rows.map((r) => r.count), 1)
  return (
    <div style={{ display: 'grid', gap: 10 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 14px' }}>
        {levels.filter((l) => LEVEL_FILL[l.type]).map((l) => (
          <span key={l.type} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 600 }}>
            <span style={{ width: 10, height: 10, background: LEVEL_FILL[l.type][0], flex: 'none' }} />
            {l.label} records
          </span>
        ))}
      </div>
      {rows.map((r) => (
        <div key={r.code || r.name} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span title={r.name} className="am-recstack-label">{r.name || r.code}</span>
          <div style={{ flex: 1, display: 'flex', height: 18, minWidth: 0 }}>
            <div style={{ display: 'flex', width: `${(r.count / max) * 100}%`, minWidth: 18 }}>
              {keys.map((k) => {
                const n = r[k.toLowerCase()] || 0
                return n > 0 ? (
                  <div key={k} title={`${n} ${k.toLowerCase()} record${n === 1 ? '' : 's'}`}
                    style={{ flex: n, background: LEVEL_FILL[k][0], display: 'flex', alignItems: 'center', justifyContent: 'center', minWidth: 16 }}>
                    <span className="asw-num" style={{ fontSize: 11, lineHeight: 1, fontWeight: 800, color: LEVEL_FILL[k][1] }}>{n}</span>
                  </div>
                ) : null
              })}
            </div>
          </div>
          <span className="asw-num" style={{ width: 24, flex: 'none', textAlign: 'right', fontSize: 12, fontWeight: 800, color: NAVY_DARK }}>{r.count}</span>
        </div>
      ))}
    </div>
  )
}

/* ── Stars of the meet ───────────────────────────────────────────────── */
function StarMedals({ s, small = false }) {
  const total = s.gold + s.silver + s.bronze
  if (!total) return <span className="sm-medals" />
  return (
    <span className={`sm-medals${small ? ' sm-medals-s' : ''}`} aria-label={`${s.gold} gold, ${s.silver} silver, ${s.bronze} bronze`}>
      {[['gold', s.gold], ['silver', s.silver], ['bronze', s.bronze]].map(([k, n]) => (
        <span key={k} className={`sm-medal sm-medal-${k}${n ? '' : ' sm-medal-0'}`} aria-hidden="true">{n}</span>
      ))}
    </span>
  )
}

function StarCard({ s, rank }) {
  return (
    <Link to={`/swimmers/${s.swimmer_id}`} className="sm-card">
      <span className="sm-rank asw-num">{rank}</span>
      <span className="sm-photo">
        <Pic kind="person" w={160} src={s.photo} alt="" fallback={<span className="ap-initials-fill" aria-hidden="true">{nameInitials(s.name)}</span>} />
      </span>
      <span className="sm-body">
        <span className="sm-name">{s.name}</span>
        <span className="sm-country"><Flag code={s.nationality_code} name={s.nationality} /> {s.nationality}</span>
        <StarMedals s={s} />
        <span className="sm-facts">
          {s.best_points ? <span><b className="asw-num">{formatPoints(s.best_points)}</b> · {s.best_event}</span> : null}
          {s.records > 0 && <span className="tag tag-accent sm-rec">{s.records} record{s.records === 1 ? '' : 's'}</span>}
        </span>
      </span>
    </Link>
  )
}

/* ── Layout bits ────────────────────────────────────────────────────── */

/* `center`: the content sits in the middle of the panel when a taller
   neighbour in the row stretches it (a chart must not hang at the top). */
export function Panel({ title, children, style, center = false }) {
  return (
    <div className="qs-panel" style={center ? { display: 'flex', flexDirection: 'column', ...style } : style}>
      {title && <div className="qs-panel-title">{title}</div>}
      {center ? <div style={{ flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>{children}</div> : children}
    </div>
  )
}

export function SectionBar({ n, title }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12, margin: '6px 0 2px' }}>
      <span style={{ width: 24, height: 24, borderRadius: '50%', background: NAVY, color: '#fff', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontSize: 12, fontWeight: 800, flex: 'none' }}>{n}</span>
      <h2 style={{ margin: 0, fontSize: 16, letterSpacing: '0.08em', textTransform: 'uppercase', color: NAVY_DARK }}>{title}</h2>
      <span style={{ flex: 1, height: 1, background: 'var(--color-divider)' }} />
    </div>
  )
}

function StatChip({ icon: Icon, value, label, sub, standout = false }) {
  return (
    <div className={sub !== undefined ? 'qs-chip-sub' : undefined} style={{
      // Von Restorff: one tile — the headline number — takes the brighter blue
      background: standout
        ? 'linear-gradient(145deg, #2f6cae 0%, #1a4578 50%, #0e2c4e 100%)'
        : 'linear-gradient(145deg, #1b406a 0%, #0e2744 48%, #071628 100%)',
      border: '1px solid rgba(255,255,255,0.08)', borderRadius: 14,
      boxShadow: '0 12px 24px -8px rgba(4,13,28,0.65), 0 2px 5px rgba(4,13,28,0.45), inset 0 1px 0 rgba(255,255,255,0.16), inset 0 -3px 8px rgba(0,0,0,0.38)',
      color: '#fff', padding: '16px 8px', textAlign: 'center',
      display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4,
    }}>
      <Icon size={18} aria-hidden="true" style={{ color: 'rgba(255,255,255,0.7)' }} />
      <span className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontSize: 24, fontWeight: 800, color: '#fff', lineHeight: 1.1 }}>{value}</span>
      <span style={{ fontSize: 11, fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: 'rgba(255,255,255,0.7)' }}>{label}</span>
      {/* the sub-line keeps its slot on every tile of the row, so the numbers stay level */}
      {sub !== undefined && <span className="asw-num" style={{ fontSize: 11, fontWeight: 600, color: 'rgba(255,255,255,0.85)', minHeight: 15 }}>{sub}</span>}
    </div>
  )
}

/* Overview stat box — navy 3D raised tile (icon · divider · label over number),
   matching the supplied share-poster design. */
function StatBox({ icon: Icon, value, label }) {
  return (
    <div className="qs-box">
      <span className="qs-box-ic"><Icon size={30} strokeWidth={1.6} aria-hidden="true" /></span>
      <span className="qs-box-body">
        <span className="qs-box-label">{label}</span>
        <span className="qs-box-val asw-num">{value}</span>
      </span>
    </div>
  )
}

function LegendDot({ color, children }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 600 }}>
      <span style={{ width: 9, height: 9, borderRadius: '50%', background: color, flex: 'none' }} />
      {children}
    </span>
  )
}

/* Every card has the same three rows — a two-line title slot, the figure,
   then name + one reserved sub-line — so figures and names line up across
   the row whatever the title length (Prägnanz). */
function PerfCard({ title, value, unit, name, code, event, gold = false }) {
  return (
    <div className="am-perf-card">
      <div className="am-perf-title">{title}</div>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 4, flexWrap: 'wrap' }}>
        <span className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontSize: 32, fontWeight: 800, color: gold ? GOLD : '#fff', lineHeight: 1 }}>{value}</span>
        {unit && <span style={{ fontSize: 11, fontWeight: 700, color: 'rgba(255,255,255,0.7)' }}>{unit}</span>}
      </div>
      <div className="am-perf-who">
        <div>{name}{code ? ` (${code})` : ''}</div>
        <div className="am-perf-sub">{event || '\u00a0'}</div>
      </div>
    </div>
  )
}

function ProgressRow({ icon: Icon, label, value }) {
  return (
    <div className="hair-b" style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '8px 0' }}>
      <Icon size={15} aria-hidden="true" style={{ color: NAVY, flex: 'none' }} />
      <span style={{ fontSize: 13, fontWeight: 600 }}>{label}</span>
      <span className="asw-num" style={{ marginLeft: 'auto', fontSize: 14, fontWeight: 800, color: NAVY_DARK }}>{value}</span>
    </div>
  )
}

/* ── Shared Quick Statistics body (home page + meet Overview tab) ───── */

export default function QuickStatsView({ data, stars, pad = false, medalsLink = '/medals', headline = false }) {
  const { counts, participation, medals, performance: perf, records, progress } = data
  const mf = participation.male + participation.female || 1
  const malePct = Math.round((participation.male / mf) * 1000) / 10
  const femalePct = Math.round(1000 - malePct * 10) / 10

  // National/Other meets rank medals by club; international by country
  const medalsByClub = medals.scope === 'club'
  const medalEntity = medalsByClub ? 'Club' : 'Country'
  const shortLabel = (r) => r.code || ((r.name || '').length > 14 ? `${r.name.slice(0, 13)}…` : r.name)

  // Medal share: top 4 entities + others
  const shareColors = [NAVY, BLUE, GOLD, 'var(--color-accent-400)']
  const shareTop = medals.table.slice(0, 4).map((r, i) => ({ label: shortLabel(r), value: r.total, color: shareColors[i] }))
  const othersTotal = medals.table.slice(4).reduce((s, r) => s + r.total, 0)
  const shareSegs = othersTotal > 0 ? [...shareTop, { label: 'Others', value: othersTotal, color: 'var(--color-neutral-300)' }] : shareTop

  const recCounters = [{ label: 'Total Records', count: records.total, color: NAVY_DARK }].concat(
    records.by_type.slice(0, 5).map((t, i) => ({
      label: `${t.label} Records`, count: t.count,
      // the same colour a level has in the chart below (gold stays for medals)
      color: { ARAB: NAVY_DARK, GCC: 'var(--color-accent-500)', NATIONAL: 'var(--color-accent-300)' }[t.type]
        || [NAVY, BLUE, 'var(--color-accent-400)'][i % 3],
    })))

  const chips = [
    [Globe, counts.countries, 'Countries'],
    [Users, counts.swimmers, 'Swimmers'],
    [Shield, counts.clubs, 'Clubs / Teams'],
    [Waves, counts.events, 'Events'],
    [ClipboardList, formatNumber(counts.results), 'Results'],
    [MedalIcon, counts.medals, 'Medals'],
    [Trophy, counts.records, 'Records'],
    [TrendingUp, formatNumber(counts.personal_bests), 'Personal Bests'],
  ]

  // Home: six headline figures instead of eight counts (Miller's Law) — the
  // size of the meet, how widely the medals were spread, the records, and the
  // best swim as a score. No swimmer is named (Home shows general content).
  const who = medalsByClub ? 'Clubs' : 'Nations'
  const entrants = medalsByClub ? counts.clubs : counts.countries
  const onPodium = medals.table.filter((r) => r.total > 0).length
  const recSplit = records.by_type.filter((t) => t.count > 0).slice(0, 3).map((t) => `${t.count} ${t.label}`).join(' · ')
  const headlineChips = [
    { icon: medalsByClub ? Shield : Globe, value: entrants, label: who, sub: '' },
    { icon: Users, value: formatNumber(counts.swimmers), label: 'Swimmers', sub: `${participation.male} men · ${participation.female} women` },
    { icon: MedalIcon, value: formatNumber(counts.medals), label: 'Medals awarded', sub: '' },
    { icon: Award, value: onPodium, label: `${who} on the podium`, sub: entrants ? `of ${entrants}` : '' },
    { icon: Trophy, value: counts.records, label: 'Records broken', sub: recSplit, standout: counts.records > 0 },
    perf.best_overall && { icon: TrendingUp, value: formatNumber(perf.best_overall.points), label: 'Top swim', sub: 'World Aquatics points' },
  ].filter(Boolean)

  return (
    // `pad` aligns the meet Overview tab with the other tabs' .pad gutters
    // (24/32 desktop, 18/16 phone); the home page keeps its own 16px gutters
    <div className={pad ? 'container pad' : 'container'} style={{ display: 'grid', gap: 16, ...(pad ? { paddingBottom: 40 } : { padding: '16px 16px 40px' }) }}>
      {/* ── Stat chips ── */}
      {headline ? (
        <div className="qs-cards-6" style={{ '--qs-n': headlineChips.length }}>
          {headlineChips.map((c) => <StatChip key={c.label} {...c} />)}
        </div>
      ) : (
        <div className="qs-boxes">
          {chips.map(([Icon, value, label]) => <StatBox key={label} icon={Icon} value={value} label={label} />)}
        </div>
      )}

      {/* ── 1 · Participation ── */}
      <SectionBar n={1} title="Participation" />
      <div className="qs-cols-3">
        {(participation.by_club || []).length > 0 ? (
          /* National/Other meets: one shared flag — entries by CLUB instead */
          <Panel title="Swimmers by Club">
            <HBars rows={participation.by_club.map((c) => ({ label: c.name, value: c.count }))} />
          </Panel>
        ) : (
          <Panel title="Swimmers by Country (Top 8)">
            <VBars data={participation.by_country.map((c) => ({ label: c.code, value: c.count }))} />
          </Panel>
        )}
        <Panel title="Men vs Women" center>
          {participation.male === 0 || participation.female === 0 ? (
            /* single-sex meet: a 100%/0% donut says nothing — state it plainly */
            <div style={{ textAlign: 'center', padding: '26px 0' }}>
              <div className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 40, lineHeight: 1, color: NAVY }}>{counts.swimmers}</div>
              <div className="micro" style={{ marginTop: 8 }}>
                {participation.female === 0 ? 'Men only' : 'Women only'}
              </div>
            </div>
          ) : (
            <>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 16, flexWrap: 'wrap' }}>
                <div style={{ textAlign: 'right' }}>
                  <div className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontSize: 20, fontWeight: 800, color: NAVY }}>{malePct}%</div>
                  <div className="asw-num" style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-neutral-700)' }}>{participation.male}</div>
                </div>
                <Donut segments={[
                  /* drawn clockwise from 12 o'clock: women first, so each arc
                     sits on the side of its own figure (Proximity) */
                  { label: 'Women', value: participation.female, color: BLUE },
                  { label: 'Men', value: participation.male, color: NAVY },
                ]} centerTop={counts.swimmers} centerBot="SWIMMERS" />
                <div>
                  <div className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontSize: 20, fontWeight: 800, color: NAVY_DARK }}>{femalePct}%</div>
                  <div className="asw-num" style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-neutral-700)' }}>{participation.female}</div>
                </div>
              </div>
              <div style={{ display: 'flex', justifyContent: 'center', gap: 16, marginTop: 10 }}>
                <LegendDot color={NAVY}>Men ({participation.male})</LegendDot>
                <LegendDot color={BLUE}>Women ({participation.female})</LegendDot>
              </div>
            </>
          )}
        </Panel>
        <Panel title="Entries by Age Group">
          {participation.age_groups
            ? <VBars data={participation.age_groups.map((g) => ({ label: g.label, value: g.count }))} color={BLUE} />
            : <Empty label="Age data not available" />}
        </Panel>
      </div>

      {/* ── Stars of the meet (meet Overview tab only) ──
          Who took the most home: a podium of three, then the next five.
          Serial Position: the leaders sit first and largest; each card
          answers "how many medals, how good, any records" at a glance. */}
      {(stars || []).length > 0 && (
        <Panel title="Stars of the Meet">
          <div className="sm-note">Ranked by individual medals — gold, then silver, then bronze — and by best swim.</div>
          <div className="sm-top">
            {stars.slice(0, 3).map((s, i) => <StarCard key={s.swimmer_id} s={s} rank={i + 1} />)}
          </div>
          {stars.length > 3 && (
            <div className="sm-rest">
              {stars.slice(3).map((s, i) => (
                <Link key={s.swimmer_id} to={`/swimmers/${s.swimmer_id}`} className="sm-row">
                  <span className="sm-row-rank asw-num">{i + 4}</span>
                  <Flag code={s.nationality_code} name={s.nationality} />
                  <span className="sm-row-name">{s.name}</span>
                  <StarMedals s={s} small />
                  <span className="sm-row-pts asw-num">{s.best_points ? formatPoints(s.best_points) : ''}</span>
                </Link>
              ))}
            </div>
          )}
        </Panel>
      )}

      {/* ── 2 · Medals ── */}
      <SectionBar n={2} title="Medals" />
      <div className="qs-cols-3">
        <Panel title="Medal Table – Top 5">
          <MedalStandings
            rows={medals.table}
            maxRows={5}
            showPodium={false}
            entityHeader={medalEntity}
            rowKey={(r) => r.code || r.name}
            renderEntity={(r) => medalsByClub ? (
              <span title={r.name} style={{ fontWeight: 800, display: 'inline-block', maxWidth: 140, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', verticalAlign: 'bottom' }}>{r.name}</span>
            ) : (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontWeight: 800 }}>
                <Flag code={r.code} name={r.name} /> {r.code}
              </span>
            )}
          />
          <div style={{ marginTop: 4, textAlign: 'center' }}>
            <Link to={medalsLink} style={{ display: 'inline-flex', alignItems: 'center', minHeight: 36, padding: '0 10px', fontSize: 12, fontWeight: 700 }}>View full medal table →</Link>
          </div>
        </Panel>
        <Panel title={`Medals by ${medalEntity} (Top 10)`}>
          <div style={{ display: 'flex', gap: 16, marginBottom: 10 }}>
            <LegendDot color={GOLD}>Gold</LegendDot>
            <LegendDot color="var(--color-neutral-400)">Silver</LegendDot>
            <LegendDot color={BRONZE}>Bronze</LegendDot>
          </div>
          <MedalStack rows={medals.table.slice(0, 10)} wide={medalsByClub} />
        </Panel>
        <Panel title={`Medal Share by ${medalEntity}`} center>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16, justifyContent: 'center', flexWrap: 'wrap' }}>
            <Donut segments={shareSegs} centerTop={medals.total} centerBot="TOTAL MEDALS" />
            <div style={{ display: 'grid', gap: 8 }}>
              {shareSegs.map((s) => (
                <div key={s.label} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16 }}>
                  <LegendDot color={s.color}>{s.label}</LegendDot>
                  <span className="asw-num" style={{ fontSize: 12, fontWeight: 800, color: NAVY_DARK }}>
                    {Math.round((s.value / (medals.total || 1)) * 100)}%
                  </span>
                </div>
              ))}
            </div>
          </div>
        </Panel>
      </div>

      {/* ── 3 · Performance ── */}
      <SectionBar n={3} title="Performance" />
      {/* equal columns for however many cards there are (5 or 6); on a phone
          two across with the odd last card spanning the row — no hole, no orphan */}
      <div className="am-perf">
        {perf.best_overall && (
          <PerfCard title="Best Performance Overall" value={formatNumber(perf.best_overall.points)} unit="pts"
            name={perf.best_overall.name} code={perf.best_overall.code} event={perf.best_overall.event} />
        )}
        {perf.best_male && (
          <PerfCard title="Best Performance · Men" value={formatNumber(perf.best_male.points)} unit="pts"
            name={perf.best_male.name} code={perf.best_male.code} event={perf.best_male.event} />
        )}
        {perf.best_female && (
          <PerfCard title="Best Performance · Women" value={formatNumber(perf.best_female.points)} unit="pts"
            name={perf.best_female.name} code={perf.best_female.code} event={perf.best_female.event} />
        )}
        {perf.most_golds && (
          <PerfCard title="Most Gold Medals" value={perf.most_golds.count} unit={perf.most_golds.count === 1 ? 'gold' : 'golds'} gold
            name={perf.most_golds.name} code={perf.most_golds.code} />
        )}
        {perf.most_pbs && (
          <PerfCard title="Most Personal Bests" value={perf.most_pbs.count} unit={perf.most_pbs.count === 1 ? 'PB' : 'PBs'}
            name={perf.most_pbs.name} code={perf.most_pbs.code} />
        )}
        {perf.biggest_improvement && (() => {
          // drops of a minute or more read as m:ss.cc, matching the Most Improved tab
          const sec = parseFloat(perf.biggest_improvement.seconds)
          const asTime = isFinite(sec) && sec >= 60
          const shown = asTime ? `${Math.floor(sec / 60)}:${(sec % 60).toFixed(2).padStart(5, '0')}` : perf.biggest_improvement.seconds
          return (
            <PerfCard title="Biggest Improvement" value={`−${shown}`} unit={asTime ? 'min:sec' : 'sec'}
              name={perf.biggest_improvement.name} code={perf.biggest_improvement.code}
              event={perf.biggest_improvement.event} />
          )
        })()}
      </div>
      {(perf.top5.length > 0 || perf.strongest) && (
        <div className="qs-perf-2">
          {perf.top5.length > 0 && (
            <Panel title="Top 5 Performances (by Points)">
              <HBars wide color="var(--color-accent-500)" rows={perf.top5.map((t) => ({
                label: `${t.name}${t.code ? ` (${t.code})` : ''}`, sub: t.event,
                value: t.points, shown: formatPoints(t.points),
              }))} />
            </Panel>
          )}
          {/* who brought the quality: swims at a high points level per nation
              (per club at a one-nation meet) — individuals on the left, teams here */}
          {perf.strongest && (
            <Panel title={`Strongest ${perf.strongest.scope === 'club' ? 'Clubs' : 'Nations'} — Swims of ${perf.strongest.floor}+ Points`}>
              <HBars color={NAVY} rows={perf.strongest.rows.map((r) => ({ label: r.label, value: r.count }))} />
            </Panel>
          )}
        </div>
      )}

      {/* ── 4 · Records + 5 · Progress ── */}
      <div className="qs-main-2">
        <div style={{ display: 'grid', gap: 16 }}>
          <SectionBar n={4} title="Records" />
          {/* equal columns filling the width (4 tiles → 4 columns, 2×2 on a phone) */}
          <div className="am-rec">
            {recCounters.map((c) => (
              <div key={c.label} className="qs-panel" style={{ padding: '12px 8px', textAlign: 'center' }}>
                {/* contrast: numerals are navy; the series colour is a marker under the number */}
                <div className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontSize: 24, fontWeight: 800, color: NAVY_DARK }}>{c.count}</div>
                <div aria-hidden="true" style={{ width: 22, height: 3, background: c.color, margin: '5px auto 4px' }} />
                <div className="am-rec-label">{c.label}</div>
              </div>
            ))}
          </div>
          {(records.by_day || records.by_country.length > 0) && (
            /* single chart → single column, no dead half */
            <div className="qs-rec-charts" style={records.by_day && records.by_country.length > 0 ? undefined : { gridTemplateColumns: '1fr' }}>
              {records.by_day && (
                <Panel title="Records Broken Each Day">
                  <VBars color="var(--color-accent-500)" data={records.by_day.map((p, i, all) => ({
                    label: `Day ${p.day}`,
                    // older payloads only carry the running total
                    value: p.count ?? (p.cumulative - (i ? all[i - 1].cumulative : 0)),
                  }))} />
                </Panel>
              )}
              {records.by_country.length > 0 && (
                <Panel title={`Records by ${records.holder_scope === 'club' ? 'Club' : 'Country'}`}>
                  <RecordStack rows={records.by_country} levels={records.by_type} />
                </Panel>
              )}
            </div>
          )}
          {records.total === 0 && (
            <Panel><Empty label="No records were broken at this meet" /></Panel>
          )}
        </div>
        <div style={{ display: 'grid', gap: 16, alignContent: 'start' }}>
          <SectionBar n={5} title="Championship Progress" />
          <Panel>
            <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 8 }}>
              <Donut segments={[
                { label: 'Completed', value: progress.percent, color: BLUE },
                { label: 'Remaining', value: Math.max(100 - progress.percent, 0), color: 'var(--color-neutral-200)' },
              ]} centerTop={`${progress.percent}%`} centerBot="COMPLETED" />
            </div>
            <ProgressRow icon={CheckCircle2} label="Events Completed" value={`${progress.events_completed} / ${progress.events_total}`} />
            <ProgressRow icon={FlagIcon} label="Finals Completed" value={progress.finals_completed} />
            <ProgressRow icon={Timer} label="Heats Completed" value={progress.heats_completed} />
            <ProgressRow icon={Trophy} label="Records Broken" value={progress.records_broken} />
            <ProgressRow icon={Award} label="Medals Awarded" value={progress.medals_awarded} />
          </Panel>
        </div>
      </div>
    </div>
  )
}
