import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  BarChart3, Trophy, Medal, Users, Hourglass, TrendingUp,
  User, Layers, SkipForward, Flag as FlagIcon, Download, ArrowLeft,
} from 'lucide-react'
import { getReportCatalogue, runReport } from '../api/reports'
import { getChampionships, getClassifications, getSubClassifications } from '../api/championships'
import { getCountries, getEvents } from '../api/core'
import { searchSwimmers } from '../api/swimmers'
import Flag from '../components/Flag'
import Pic from '../components/Pic'
import { PageHead, Loading, Empty, Stepper, Seg } from '../components/ui'
import { formatDate, poolLabel, MONTHS_FULL } from '../utils'

/* Catalogue-driven report wizard (boss's ARABSWIM_Reports deck, pages 1-6):
   three steps — section grid → question + filters → answer — every number
   deterministic from /reports/run/. Jakob's Law: same stepper, selects and
   navy tiles used elsewhere on the site. */

const SECTION_ICONS = {
  ranking: BarChart3, records: Trophy, medals: Medal, participation: Users,
  age: Hourglass, performance: TrendingUp, swimmers: User, most: Layers,
  last: SkipForward, first: FlagIcon,
}

// Mirrors records.Record.RECORD_TYPE_CHOICES (values the backend filters on)
const RECORD_TYPES = ['ARAB', 'NATIONAL', 'GCC', 'AFRICAN', 'ASIAN',
  'MEDITERRANEAN', 'ISLAMIC', 'WORLD', 'OLYMPIC']
const LIMITS = [10, 20, 50, 100]
const STEPS = ['Section', 'Question & filters', 'Answer']

function list(d) { return Array.isArray(d) ? d : d?.results || [] }

function downloadCsv(filename, headers, rows) {
  const esc = (v) => {
    const s = v === null || v === undefined ? '' : String(v)
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  const csv = [headers, ...rows].map((r) => r.map(esc).join(',')).join('\n')
  const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  URL.revokeObjectURL(a.href)
}

/* ── Filter inputs, one per schema type ─────────────────────────────── */

const CTRL = { width: '100%', height: 40 } // Fitts's Law: 40px controls

function SwimmerSearch({ value, onChange }) {
  const [q, setQ] = useState('')
  const [picked, setPicked] = useState(null)
  const [results, setResults] = useState([])
  const [open, setOpen] = useState(false)
  const box = useRef(null)

  useEffect(() => {
    if (!q.trim() || q.trim().length < 2) { setResults([]); return }
    const t = setTimeout(() => {
      searchSwimmers(q.trim())
        .then((res) => { setResults(list(res.data).slice(0, 12)); setOpen(true) })
        .catch(() => setResults([]))
    }, 300) // Doherty Threshold: debounced live search
    return () => clearTimeout(t)
  }, [q])

  useEffect(() => {
    const close = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])

  useEffect(() => { if (!value) { setPicked(null); setQ('') } }, [value])

  if (picked) {
    return (
      <div style={{ ...CTRL, display: 'flex', alignItems: 'center', gap: 8, border: '1px solid var(--color-divider)', padding: '0 10px' }}>
        {picked.nationality_code && <Flag code={picked.nationality_code} name={picked.name} />}
        <span style={{ fontWeight: 600, fontSize: 14, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{picked.name}</span>
        <button type="button" className="btn btn-secondary" style={{ marginLeft: 'auto', height: 28, padding: '0 10px' }}
          onClick={() => { setPicked(null); onChange('') }}>
          Change
        </button>
      </div>
    )
  }
  return (
    <div ref={box} style={{ position: 'relative' }}>
      <input className="input" style={CTRL} placeholder="Search a swimmer…" aria-label="Search a swimmer"
        autoComplete="off" value={q} onChange={(e) => setQ(e.target.value)}
        onFocus={() => results.length && setOpen(true)} />
      {open && results.length > 0 && (
        <div style={{
          position: 'absolute', top: 40, left: 0, right: 0, zIndex: 20,
          background: 'var(--color-surface, #fff)', border: '1px solid var(--color-divider)',
          maxHeight: 320, overflowY: 'auto',
        }}>
          {results.map((s) => (
            <div key={s.id} role="button" tabIndex={0}
              style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 10px', cursor: 'pointer' }}
              onMouseDown={() => { setPicked(s); onChange(String(s.id)); setOpen(false) }}>
              {(s.nationality_code || s.country_code) && <Flag code={s.nationality_code || s.country_code} name={s.name} />}
              <span style={{ fontSize: 14 }}>{s.name}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function FilterInput({ f, value, onChange, lookups }) {
  const set = (v) => onChange(f.key, v)
  switch (f.type) {
    case 'event':
      return (
        <select className="select" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)}>
          <option value="">{f.required ? 'Choose an event…' : 'All events'}</option>
          {lookups.eventGroups.map((g) => (
            <optgroup key={g.stroke} label={g.stroke}>
              {g.events.map((ev) => <option key={ev.id} value={ev.id}>{ev.name}</option>)}
            </optgroup>
          ))}
        </select>
      )
    case 'country':
      return (
        <select className="select" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)}>
          <option value="">All Arab countries</option>
          {lookups.countries.filter((c) => c.region !== 'OTHER').map((c) => <option key={c.id} value={c.code}>{c.name}</option>)}
        </select>
      )
    case 'classification':
      return (
        <select className="select" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)}>
          <option value="">All classifications</option>
          {lookups.classifications.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      )
    case 'sub_classification':
      return (
        <select className="select" style={CTRL} aria-label={f.label} value={value}
          disabled={!lookups.subClasses.length} onChange={(e) => set(e.target.value)}>
          <option value="">{lookups.subClasses.length ? 'All sub-classifications' : 'Pick a classification first'}</option>
          {lookups.subClasses.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      )
    case 'championship':
      return (
        <select className="select" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)}>
          <option value="">{f.required ? 'Choose a championship…' : 'All championships'}</option>
          {lookups.championships.map((c) => (
            <option key={c.id} value={c.id}>{c.name}{c.date ? ` — ${c.date.slice(-4)}` : ''}</option>
          ))}
        </select>
      )
    case 'swimmer':
      return <SwimmerSearch value={value} onChange={set} />
    case 'pool':
      return (
        <select className="select" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)}>
          <option value="">All pools</option>
          <option value="LCM">{poolLabel('LCM')}</option>
          <option value="SCM">{poolLabel('SCM')}</option>
        </select>
      )
    case 'gender':
      return (
        <select className="select" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)}>
          <option value="">All</option><option value="M">Men</option><option value="F">Women</option>
        </select>
      )
    case 'record_type':
      return (
        <select className="select" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)}>
          <option value="">All levels</option>
          {RECORD_TYPES.map((t) => <option key={t} value={t}>{t.charAt(0) + t.slice(1).toLowerCase()}</option>)}
        </select>
      )
    case 'limit':
      return (
        <select className="select" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)}>
          {LIMITS.map((n) => <option key={n} value={n}>Top {n}</option>)}
        </select>
      )
    case 'date':
      return <input type="date" className="input" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)} />
    case 'number':
      return <input type="number" className="input" style={CTRL} aria-label={f.label} min="0" value={value} onChange={(e) => set(e.target.value)} />
    case 'barrier':
      return <input className="input asw-num" style={CTRL} aria-label={f.label} placeholder="25.50 or 1:02.30"
        value={value} onChange={(e) => set(e.target.value)} />
    case 'bool':
      return (
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, height: 40, cursor: 'pointer', fontSize: 14, fontWeight: 600 }}>
          <input type="checkbox" checked={value === '1'} onChange={(e) => set(e.target.checked ? '1' : '')} />
          Yes
        </label>
      )
    default:
      return <input className="input" style={CTRL} aria-label={f.label} value={value} onChange={(e) => set(e.target.value)} />
  }
}

/* The backend exposes age_min/age_max and date_from/date_to as four raw
   inputs. The form shows each pair as one control (Hick's Law): an age-group
   select (U10…U18, same meaning as the rankings page: U14 = 14 and under)
   and a year select — each with a custom option that reveals the raw pair. */
function collapsePairs(filters) {
  const keys = new Set(filters.map((f) => f.key))
  const out = []
  for (const f of filters) {
    if (f.key === 'age_min' && keys.has('age_max')) continue
    if (f.key === 'age_max' && keys.has('age_min')) { out.push({ key: 'age_group', label: 'Age', type: 'age_group' }); continue }
    if (f.key === 'date_from' && keys.has('date_to')) continue
    if (f.key === 'date_to' && keys.has('date_from')) { out.push({ key: 'period', label: 'Period', type: 'period' }); continue }
    out.push(f)
  }
  return out
}

const AGE_GROUP_OPTIONS = ['U10', 'U11', 'U12', 'U13', 'U14', 'U15', 'U16', 'U17', 'U18']

function AgeGroupFilter({ values, onChange }) {
  const [custom, setCustom] = useState(false)
  const picked = custom ? 'custom' : (values.age_max && !values.age_min ? `U${values.age_max}` : '')
  const pick = (v) => {
    if (v === 'custom') { setCustom(true); return }
    setCustom(false)
    onChange('age_min', '')
    onChange('age_max', v ? v.slice(1) : '')
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      <select className="select" style={CTRL} aria-label="Age group" value={picked} onChange={(e) => pick(e.target.value)}>
        <option value="">All ages (open)</option>
        {AGE_GROUP_OPTIONS.map((g) => <option key={g} value={g}>{g} — {g.slice(1)} and under</option>)}
        <option value="custom">Custom age range…</option>
      </select>
      {custom && (
        <div style={{ display: 'flex', gap: 8 }}>
          <input type="number" className="input" style={{ ...CTRL, minWidth: 0 }} min="0" placeholder="Min age"
            aria-label="Min age" value={values.age_min ?? ''} onChange={(e) => onChange('age_min', e.target.value)} />
          <input type="number" className="input" style={{ ...CTRL, minWidth: 0 }} min="0" placeholder="Max age"
            aria-label="Max age" value={values.age_max ?? ''} onChange={(e) => onChange('age_max', e.target.value)} />
        </div>
      )}
    </div>
  )
}

function PeriodFilter({ values, onChange, years }) {
  const from = values.date_from ?? ''
  const to = values.date_to ?? ''
  const yearPicked = from.endsWith('-01-01') && to === `${from.slice(0, 4)}-12-31` ? from.slice(0, 4) : ''
  const [custom, setCustom] = useState(!!(from || to) && !yearPicked)
  const picked = custom ? 'custom' : yearPicked
  const pick = (v) => {
    if (v === 'custom') { setCustom(true); return }
    setCustom(false)
    onChange('date_from', v ? `${v}-01-01` : '')
    onChange('date_to', v ? `${v}-12-31` : '')
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      <select className="select" style={CTRL} aria-label="Period" value={picked} onChange={(e) => pick(e.target.value)}>
        <option value="">All time</option>
        {years.map((y) => <option key={y} value={y}>{y}</option>)}
        <option value="custom">Custom dates…</option>
      </select>
      {custom && (
        <div style={{ display: 'flex', gap: 8 }}>
          <input type="date" className="input" style={{ ...CTRL, minWidth: 0 }} aria-label="From date"
            value={from} onChange={(e) => onChange('date_from', e.target.value)} />
          <input type="date" className="input" style={{ ...CTRL, minWidth: 0 }} aria-label="To date"
            value={to} onChange={(e) => onChange('date_to', e.target.value)} />
        </div>
      )}
    </div>
  )
}

/* ── Answer rendering ───────────────────────────────────────────────── */

function cellValue(row, col) {
  const v = row[col.key]
  if (v === null || v === undefined || v === '') return '—'
  if (col.type === 'date') return formatDate(v)
  return v
}

function Cell({ row, col, dark }) {
  if (col.key === 'swimmer' && row.swimmer_id) {
    return (
      <Link to={`/swimmers/${row.swimmer_id}`}
        style={{ fontWeight: 700, color: 'inherit', ...(dark ? { textDecoration: 'none' } : {}) }}>
        {row.swimmer}
      </Link>
    )
  }
  if (col.type === 'country') {
    return (
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
        {row.country_code && <Flag code={row.country_code} name={row.country || ''} />}
        {row.country || '—'}
      </span>
    )
  }
  const mono = col.align === 'time' || col.align === 'num'
  return (
    <span className={mono ? 'asw-num' : undefined}
      style={col.align === 'time' ? { fontWeight: 700, color: dark ? '#fff' : undefined } : undefined}>
      {cellValue(row, col)}
    </span>
  )
}

/* Swimmers → profile answers render as one summary card — who the swimmer is,
   the headline numbers, then a best-time tile per event — not a bare table. */
function SwimmerProfileCard({ rows, meta }) {
  const s = meta?.swimmer || {}
  const best = rows.reduce((acc, r) => (r.fina && (!acc || r.fina > (acc.fina || 0)) ? r : acc), null)
  const initials = (s.name || '?').split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase()
  const m = s.medals || {}
  const hasMedals = (m.gold || 0) + (m.silver || 0) + (m.bronze || 0) > 0
  const chips = [
    s.sex === 'M' ? 'Men' : s.sex === 'F' ? 'Women' : null,
    s.birth_year ? `Born ${s.birth_year}` : null,
    s.club || null,
  ].filter(Boolean)
  const statLabel = { fontSize: 11, fontWeight: 800, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'rgba(255,255,255,0.65)' }
  const medalDot = (bg) => ({ width: 10, height: 10, borderRadius: '50%', background: bg, display: 'inline-block', flex: 'none' })
  return (
    <div style={{ background: '#fff', border: '1px solid var(--color-neutral-300)' }}>
      {/* navy hero — the site's navy-box pattern, type reversed to white */}
      <div style={{ background: 'var(--color-accent-800)', color: '#fff', padding: 'clamp(18px, 3vw, 28px)', display: 'flex', gap: 'clamp(16px, 3vw, 28px)', alignItems: 'center', flexWrap: 'wrap' }}>
        <div style={{ width: 'clamp(92px, 20vw, 128px)', aspectRatio: '4 / 5', flex: 'none', overflow: 'hidden', background: s.photo ? 'var(--asw-portrait-bg)' : 'transparent', border: s.photo ? 'none' : '1px solid rgba(255,255,255,0.35)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          {s.photo ? <Pic kind="person" w={320} src={s.photo} alt={s.name} /> : (
            <span aria-hidden="true" style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 30, letterSpacing: '0.02em' }}>{initials}</span>
          )}
        </div>
        <div style={{ flex: '1 1 240px', minWidth: 0 }}>
          <h3 style={{ fontFamily: 'var(--font-heading)', fontSize: 'clamp(24px, 4vw, 36px)', margin: 0, letterSpacing: '-0.01em', color: '#fff' }}>{s.name || 'Swimmer'}</h3>
          {(s.country || s.country_code) && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 14, fontWeight: 600, margin: '6px 0 10px' }}>
              <Flag code={s.country_code} name={s.country} /> {s.country}
            </div>
          )}
          {chips.length > 0 && (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {chips.map((c) => (
                <span key={c} style={{ fontSize: 12, fontWeight: 700, padding: '3px 10px', border: '1px solid rgba(255,255,255,0.35)', letterSpacing: '0.02em' }}>{c}</span>
              ))}
            </div>
          )}
          {s.id && (
            <Link to={`/swimmers/${s.id}`} style={{ display: 'inline-flex', alignItems: 'center', minHeight: 40, marginTop: 4, fontSize: 13, fontWeight: 700, color: '#fff', textDecoration: 'underline', textUnderlineOffset: 4 }}>
              Full profile — results, records and medals →
            </Link>
          )}
        </div>
        <div style={{ display: 'flex', gap: 'clamp(18px, 3vw, 32px)', alignItems: 'flex-start', flexWrap: 'wrap' }}>
          <div>
            <div style={statLabel}>Events swum</div>
            <div className="asw-num" style={{ fontSize: 30, fontWeight: 800, lineHeight: 1.2 }}>{rows.length}</div>
          </div>
          {best && (
            <div>
              <div style={statLabel}>Best FINA</div>
              <div className="asw-num" style={{ fontSize: 30, fontWeight: 800, lineHeight: 1.2 }}>{best.fina}</div>
              <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.65)' }}>{best.event}</div>
            </div>
          )}
          {hasMedals && (
            <div>
              <div style={statLabel}>Medals</div>
              <div style={{ display: 'flex', gap: 14, marginTop: 6 }}>
                {[['gold', 'var(--wa-gold-head)'], ['silver', 'var(--wa-silver-head)'], ['bronze', 'var(--wa-bronze-head)']].map(([k, bg]) => (
                  <span key={k} style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <span aria-hidden="true" style={medalDot(bg)} />
                    <span className="asw-num" style={{ fontSize: 18, fontWeight: 800 }}>{m[k] || 0}</span>
                    <span className="sr-only">{k}</span>
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
      <div style={{ padding: 20 }}>
        <div style={{ fontSize: 11, fontWeight: 800, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--color-neutral-700)', marginBottom: 12 }}>Best time per event</div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))', gap: 12 }}>
          {rows.map((r) => {
            const top = best && r.event === best.event
            return (
              <div key={r.event} style={{ border: '1px solid var(--color-divider)', borderTop: top ? '3px solid var(--asw-gold)' : '3px solid var(--color-box-top)', padding: '10px 12px', position: 'relative' }}>
                {top && <span style={{ position: 'absolute', top: 8, right: 10, fontSize: 10, fontWeight: 800, letterSpacing: '0.08em', color: 'var(--asw-gold)' }}>BEST</span>}
                <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-neutral-800)' }}>{r.event}</div>
                <div className="asw-num" style={{ fontSize: 22, fontWeight: 800, lineHeight: 1.3, color: 'var(--color-accent-800)' }}>{r.time}</div>
                <div style={{ fontSize: 12, color: 'var(--color-neutral-700)' }}>
                  {r.fina ? `${r.fina} FINA` : ''}{r.fina && r.age ? ' · ' : ''}{r.age ? `age ${r.age}` : ''}
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--color-neutral-700)', marginTop: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {r.meet}{r.date ? ` — ${formatDate(r.date)}` : ''}
                </div>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

function AnswerTable({ columns, rows }) {
  return (
    <div style={{ overflowX: 'auto' }}>
      <table className="table" style={{ width: '100%' }}>
        <thead>
          <tr>
            <th className="asw-num" style={{ width: 44 }}>#</th>
            {columns.map((c) => (
              <th key={c.key} style={c.align ? { textAlign: 'right' } : undefined}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td className="asw-num" style={{ color: 'var(--color-neutral-700)' }}>{i + 1}</td>
              {columns.map((c) => (
                <td key={c.key} style={c.align ? { textAlign: 'right' } : undefined}><Cell row={r} col={c} /></td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/* Shareable poster — the boss's exact IG template (ARABSWIM_Reports deck,
   pages 3-5): light canvas, — ARABSWIM — wordmark, huge Anton headline,
   bold subtitle + course pill, "AS OF <DATE>", context line, then one navy
   gradient pill bar per row. Fixed 540px canvas exported at 2x = 1080px,
   Instagram-ready via the Download PNG button. */

const POSTER_NAVY = 'linear-gradient(180deg, #123358 0%, #071a2d 16%, #02101f 55%, #000c17 100%)'
const POSTER_INK = '#0e1047'   // wordmark, lines and date line — the template's navy-indigo
const POSTER_BLACK = '#020203' // headline and subtitle — the template prints them black
const POSTER_BAR_SHADOW = '0 3px 6px rgba(4,13,28,0.35), inset 0 1px 0 rgba(255,255,255,0.18), inset 0 -3px 6px rgba(0,0,0,0.4)'

// "AS OF 31 OCTOBER 2026" — the template writes dates long and uppercase
function posterLongDate(iso) {
  const d = new Date(String(iso).length === 10 ? `${iso}T00:00:00` : iso)
  if (Number.isNaN(d.getTime())) return ''
  return `${d.getDate()} ${MONTHS_FULL[d.getMonth()].toUpperCase()} ${d.getFullYear()}`
}

// Bar dates are numeric DD/MM/YYYY in the template
function posterShortDate(iso) {
  const d = new Date(String(iso).length === 10 ? `${iso}T00:00:00` : iso)
  if (Number.isNaN(d.getTime())) return String(iso)
  const p = (n) => String(n).padStart(2, '0')
  return `${p(d.getDate())}/${p(d.getMonth() + 1)}/${d.getFullYear()}`
}

// A line must never wrap or clip: measure the real rendered width and
// shrink the font until it fits. 3% head-room covers letter-spacing.
let _measureCtx = null
function fitPx(text, base, maxWidth, { weight = 800, family = 'Archivo, sans-serif', min = 6 } = {}) {
  if (typeof document === 'undefined') return base
  _measureCtx = _measureCtx || document.createElement('canvas').getContext('2d')
  _measureCtx.font = `${weight} ${base}px ${family}`
  const w = _measureCtx.measureText(String(text || '').toUpperCase()).width * 1.03
  return w <= maxWidth ? base : Math.max(min, Math.floor((base * maxWidth / w) * 2) / 2)
}

// The headline states WHAT the table shows, swimmingstats-style
// ("MOST DECORATED SWIMMERS AT ARAB CHAMPIONSHIPS"), built from the
// chosen filters; the admin can still overtype it.
function posterHeadline({ report, values, rows, countries, classifications, championships }) {
  const key = `${report.section}:${report.id}`
  const country = countries?.find((c) => String(c.id) === String(values?.country))?.name?.toUpperCase()
  const cls = classifications?.find((c) => String(c.id) === String(values?.classification))?.name?.toUpperCase()
  const champ = championships?.find((c) => String(c.id) === String(values?.championship))?.name?.toUpperCase()
  const barrier = values?.barrier ? String(values.barrier) : ''
  const swimmer = rows?.[0]?.swimmer ? String(rows[0].swimmer).toUpperCase() : ''
  const tail = country ? ` — ${country}` : ''
  switch (key) {
    case 'ranking:fastest_in_event':
      return country
        ? `FASTEST ${values?.dedupe === '1' ? 'SWIMMERS' : 'PERFORMANCES'}${tail}`
        : `FASTEST ARAB ${values?.dedupe === '1' ? 'SWIMMERS' : 'PERFORMANCES'}`
    case 'records:standing_on_date':
      return country ? `STANDING RECORDS${tail}` : 'STANDING ARAB RECORDS'
    case 'medals:most_decorated':
      return `MOST DECORATED SWIMMERS${cls ? ` AT ${cls} CHAMPIONSHIPS` : tail}`
    case 'medals:table_by_country':
      return `MEDAL TABLE BY COUNTRY${cls ? ` — ${cls} CHAMPIONSHIPS` : ''}`
    case 'participation:championship_recap':
      return champ || 'CHAMPIONSHIP RECAP'
    case 'age:youngest_oldest':
      return country ? `YOUNGEST AND OLDEST COMPETITORS${tail}` : 'YOUNGEST AND OLDEST ARAB COMPETITORS'
    case 'performance:season_best':
      // the report spans all swimmers; the first row's name is just one season's holder
      return 'SEASON-BEST PROGRESSION'
    case 'swimmers:profile':
      return swimmer || 'SWIMMER PROFILE'
    case 'most:swims_under_barrier':
      return `MOST SWIMS UNDER ${barrier || 'THE BARRIER'}`
    case 'last:recent_under_barrier':
      return `LATEST SWIM UNDER ${barrier || 'THE BARRIER'}`
    case 'first:first_under_barrier':
      return `FIRST SWIMMER UNDER ${barrier || 'THE BARRIER'}`
    default:
      return report.title.toUpperCase()
  }
}

// "Youssef RAMADAN" -> ["Youssef", "RAMADAN"] (surname = trailing caps words)
function splitName(full) {
  const words = String(full || '').trim().split(/\s+/)
  let i = words.length
  while (i > 1 && words[i - 1] === words[i - 1].toUpperCase() && /[A-Z]/.test(words[i - 1])) i--
  if (i === words.length || i === 0) return [words.slice(0, -1).join(' '), words[words.length - 1] || '']
  return [words.slice(0, i).join(' '), words.slice(i).join(' ')]
}

// One font size per column, shared by every row: the largest size at which
// the column's LONGEST value still fits. Per-cell fitting gave each row its
// own size and the poster looked ragged.
function posterSizes(rows, columns, nameMax, colScale = 1) {
  // 12px slack: html-to-image embeds fonts with slightly wider metrics than
  // the canvas measurement, and a name sized to the exact pixel gets clipped
  // in the exported PNG
  const nameW = Math.max(40, nameMax - 12)
  const s = { first: 12, last: 18 }
  for (const r of rows) {
    const [f, l] = splitName(r.swimmer || '')
    if (f) s.first = Math.min(s.first, fitPx(f, 12, nameW, { weight: 600, min: 7 }))
    const nm = l || f
    if (nm) s.last = Math.min(s.last, fitPx(nm, 18, nameW, { min: 8 }))
  }
  for (const c of columns) {
    if (c.key === 'swimmer' || c.type === 'swimmer') continue
    const isDate = c.type === 'date' || /date|set on/i.test(c.label)
    // inner width = the column's scaled width minus its cell padding
    const spec = c.type === 'country' ? [13, 50 * colScale - 14, { weight: 700 }]
      : c.align === 'time' ? [20, 66 * colScale - 16, { weight: 800 }]
      : isDate ? [11, 58 * colScale - 12, { weight: 700 }]
      : null
    if (!spec) continue
    s[c.key] = rows.reduce((m, r) => {
      const v = isDate ? posterShortDate(r[c.key]) : c.type === 'country' ? r.country : cellValue(r, c)
      return v ? Math.min(m, fitPx(String(v), spec[0], spec[1], spec[2])) : m
    }, spec[0])
  }
  return s
}

function PosterCell({ row, col, nameMax = 96, sizes = {} }) {
  // swimmer: flag + first name small over SURNAME bold, like the template
  if (col.key === 'swimmer' || col.type === 'swimmer') {
    const [first, last] = splitName(row.swimmer || cellValue(row, col))
    return (
      <span style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, width: '100%' }}>
        {row.country_code != null && <Flag code={row.country_code} name={row.country || ''} />}
        <span style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', lineHeight: 1.15, minWidth: 0, flex: '1 1 0' }}>
          {first && <span style={{ fontSize: sizes.first || 12, fontWeight: 600, color: 'rgba(255,255,255,0.75)', textTransform: 'uppercase', letterSpacing: '0.04em', whiteSpace: 'nowrap' }}>{first}</span>}
          <span style={{ fontSize: sizes.last || 18, fontWeight: 800, color: '#fff', textTransform: 'uppercase', lineHeight: 1.1, whiteSpace: 'nowrap' }}>{last || first}</span>
        </span>
      </span>
    )
  }
  if (col.type === 'country') {
    return <span style={{ fontSize: sizes[col.key] || 13, fontWeight: 700, textTransform: 'uppercase', color: 'rgba(255,255,255,0.92)', whiteSpace: 'nowrap' }}>{row.country || '—'}</span>
  }
  if (col.align === 'time') {
    return <span className="asw-num" style={{ fontSize: sizes[col.key] || 20, fontWeight: 800, color: '#fff', letterSpacing: '0.01em' }}>{cellValue(row, col)}</span>
  }
  if (col.align === 'num') {
    return <span className="asw-num" style={{ fontSize: 15, fontWeight: 800, color: '#fff' }}>{cellValue(row, col)}</span>
  }
  if (col.type === 'date' || /date|set on/i.test(col.label)) {
    return <span className="asw-num" style={{ fontSize: sizes[col.key] || 11, fontWeight: 700, color: 'rgba(255,255,255,0.92)', letterSpacing: '0.02em', whiteSpace: 'nowrap' }}>{posterShortDate(row[col.key])}</span>
  }
  // meets and other text: condensed caps like the template's MEET column,
  // clamped to two lines so every bar keeps the template's height
  return (
    <span style={{
      fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.02em',
      color: 'rgba(255,255,255,0.92)', lineHeight: 1.25,
      display: '-webkit-box', WebkitBoxOrient: 'vertical', WebkitLineClamp: 2, overflow: 'hidden',
    }}>{cellValue(row, col)}</span>
  )
}

// The deck's poster shows RK · SWIMMER · TIME · MEET · COUNTRY · DATE.
// Reports can return more (FINA, age, splits…) — those stay in the Table
// view; the poster keeps the template's columns so it never overflows
// the 540px canvas.
function posterColumns(columns) {
  const by = (pred) => columns.find(pred)
  const sw = by((c) => c.key === 'swimmer' || c.type === 'swimmer')
  const time = by((c) => c.align === 'time')
  const meet = by((c) => c.key === 'meet' || /meet|championship/i.test(c.label))
  const country = by((c) => c.type === 'country')
  const date = by((c) => c.key === 'date' || /date|set on/i.test(c.label))
  const picked = [sw, time, meet, country, date].filter(Boolean)
  return picked.length >= 3 ? picked : columns.slice(0, 6)
}

const POSTER_COL_WIDTH = { swimmer: null, time: 66, meet: 108, country: 50, date: 58, num: 46, text: 78 }

function posterColWidth(c) {
  return c.key === 'swimmer' || c.type === 'swimmer' ? null
    : c.align === 'time' ? POSTER_COL_WIDTH.time
    : c.align === 'num' ? POSTER_COL_WIDTH.num
    : c.type === 'country' ? POSTER_COL_WIDTH.country
    : /date|set on/i.test(c.label) ? POSTER_COL_WIDTH.date
    : /meet|championship/i.test(c.label) ? POSTER_COL_WIDTH.meet
    : POSTER_COL_WIDTH.text
}

function AnswerPoster({ report, rows, columns: allColumns, meta, values, events, countries, classifications, championships }) {
  const canvasRef = useRef(null)
  const frameRef = useRef(null)  // the flex body the table must fit into
  const tableRef = useRef(null)
  // The canvas is a hard 4:5 (540x675, the IG template's 1024x1280). When the
  // natural table is taller than the space left under the headline, the whole
  // table scales down to fit; when shorter, it stretches to fill.
  const [fit, setFit] = useState(1)
  const [downloading, setDownloading] = useState(false)
  // Phone preview: shrink the fixed 540px canvas to the viewport; export is
  // taken from the canvas node itself, so the PNG stays 1080x1350.
  const [previewScale, setPreviewScale] = useState(1)
  const previewWrapRef = useRef(null)
  useLayoutEffect(() => {
    const update = () => {
      const w = previewWrapRef.current?.clientWidth || window.innerWidth
      setPreviewScale(Math.min(1, w / 540))
    }
    update()
    window.addEventListener('resize', update)
    return () => window.removeEventListener('resize', update)
  }, [])
  const columns = useMemo(() => posterColumns(allColumns), [allColumns])
  // Free width the swimmer column really gets: the fixed columns keep their
  // px widths, so when the table widens to 100/fit% the swimmer column
  // absorbs the whole surplus — nameMax must track that or names shrink
  // inside a huge empty column. During the measure pass (fit 0) assume a
  // typical 0.7 fit so row heights are measured with the final font sizes.
  // Columns are laid out as PERCENTAGES of the 500px design width, so when
  // the table widens to 100/fit% every column grows in proportion — the
  // swimmer column no longer swallows the whole surplus and leaves a gap.
  const fixedCols = columns.reduce((s, c) => s + (posterColWidth(c) || 0), 0)
  const tableW = fit > 0 ? 500 / fit : 700
  const nameMax = Math.max(60, tableW * ((500 - 34 - fixedCols) / 500) - 16 - 28)
  const cellSizes = useMemo(() => posterSizes(rows, columns, nameMax, tableW / 500), [rows, columns, nameMax, tableW])

  // Subtitle like "MEN'S 50 M FREESTYLE  [LCM]" when the filters carry it
  const gender = values?.gender === 'F' ? "WOMEN'S" : values?.gender === 'M' ? "MEN'S" : ''
  const eventName = events?.find((e) => String(e.id) === String(values?.event))?.name || ''
  const course = values?.course || values?.pool || ''

  // Every headline line starts from the chosen filters but stays editable:
  // the exported poster says what the admin typed, never a guessed date.
  // A date range filter beats the data's own last-result date.
  const defaultAsOf = values?.date_to ? `AS OF ${posterLongDate(values.date_to)}`
    : values?.date_from ? `SINCE ${posterLongDate(values.date_from)}`
    : `AS OF ${posterLongDate(meta.updated || new Date().toISOString().slice(0, 10))}`
  const [headline, setHeadline] = useState(() => posterHeadline({ report, values, rows, countries, classifications, championships }))
  // No gender/event filter → no subtitle: the headline already states the claim
  const [subtitle, setSubtitle] = useState([gender, eventName.toUpperCase()].filter(Boolean).join(' '))
  const [asOfLine, setAsOfLine] = useState(defaultAsOf)
  // The template carries no context line under the date — start blank,
  // the admin types one only when a poster needs it
  const [contextLine, setContextLine] = useState('')

  // Two passes: fit 0 renders the table at its NATURAL height (no stretch, no
  // scale) purely to measure it; the second pass compares that against the
  // frame. Measuring a height:100% table returned inflated scrollHeights and
  // shrank a 10-row poster to 0.69 with a dead band under it.
  useLayoutEffect(() => { setFit(0) }, [rows, columns, headline, subtitle, asOfLine, contextLine])
  useLayoutEffect(() => {
    if (fit !== 0) return
    const f = frameRef.current
    const t = tableRef.current
    if (!f || !t) return
    const need = t.scrollHeight
    const avail = f.clientHeight
    setFit(need > avail + 1 ? Math.max(0.6, avail / need) : 1)
  }, [fit, rows, columns, headline, subtitle, asOfLine, contextLine])

  const download = async () => {
    if (!canvasRef.current || downloading) return
    setDownloading(true)
    try {
      const { toPng } = await import('html-to-image')
      const dataUrl = await toPng(canvasRef.current, { pixelRatio: 2, cacheBust: true })
      const a = document.createElement('a')
      a.href = dataUrl
      a.download = `arabswim-${report.id}-${new Date().toISOString().slice(0, 10)}.png`
      a.click()
    } catch {
      notifyPosterError()
    } finally {
      setDownloading(false)
    }
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'center', margin: '0 0 12px' }}>
        <button type="button" className="btn btn-primary" onClick={download} disabled={downloading}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <Download size={15} /> {downloading ? 'Preparing…' : 'Download PNG (1080px, ready for IG)'}
        </button>
      </div>
      {/* Tesler's Law: the filters prefill every line, the admin only edits
          what the data got wrong. Blank a line to drop it from the poster. */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))', gap: 8, maxWidth: 560, margin: '0 auto 14px' }}>
        {[
          ['Headline', headline, setHeadline],
          ['Subtitle', subtitle, setSubtitle],
          ['Date line', asOfLine, setAsOfLine],
          ['Context line', contextLine, setContextLine],
        ].map(([label, val, set]) => (
          <label key={label} style={{ display: 'flex', flexDirection: 'column', gap: 3, fontSize: 11.5, fontWeight: 700, color: 'var(--color-neutral-700)', textAlign: 'left' }}>
            {label}
            <input className="input" style={{ height: 34, fontSize: 13 }} value={val} onChange={(e) => set(e.target.value)} />
          </label>
        ))}
      </div>
      {/* On a phone the 540px canvas overflowed the viewport and the preview
          was clipped: the preview scales down instead, the export stays 540. */}
      <div ref={previewWrapRef} style={{ display: 'flex', justifyContent: 'center' }}>
      <div style={{ width: 540 * previewScale, height: 675 * previewScale, overflow: 'hidden', flex: 'none' }}>
      <div style={{ transform: previewScale === 1 ? undefined : `scale(${previewScale})`, transformOrigin: 'top left' }}>
        {/* fixed 540px canvas: the exported file is identical on phone and laptop */}
        <div ref={canvasRef} style={{
          width: 540, minWidth: 540, boxSizing: 'border-box',
          // the IG template is 4:5 (1024x1280): the canvas is locked to 540x675
          // so the 2x export is always 1080x1350; the table scales to fit
          height: 675, overflow: 'hidden', display: 'flex', flexDirection: 'column',
          background: 'linear-gradient(180deg, #f2fafd 0%, #e6f1f7 100%)',
          padding: '16px 20px 30px', textAlign: 'center',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 14, color: POSTER_INK, fontWeight: 800, letterSpacing: '0.34em', fontSize: 14, fontFamily: 'var(--font-heading)' }}>
            <span style={{ width: 56, height: 2, background: POSTER_INK }} />
            ARABSWIM
            <span style={{ width: 56, height: 2, background: POSTER_INK }} />
          </div>
          {(() => {
            // A long descriptive claim takes two bigger lines instead of one tiny one
            const one = fitPx(headline, 57, 500, { weight: 400, family: "Anton, sans-serif", min: 24 })
            const wraps = one < 34
            const size = wraps ? fitPx(headline, 38, 950, { weight: 400, family: "Anton, sans-serif", min: 22 }) : one
            return (
              <div style={{ fontFamily: "'Anton', var(--font-heading)", fontWeight: 400, fontSize: size, color: POSTER_BLACK, textTransform: 'uppercase', lineHeight: 1.04, marginTop: 16, letterSpacing: '0.01em', whiteSpace: wraps ? 'normal' : 'nowrap' }}>
                {headline}
              </div>
            )
          })()}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 10, marginTop: 10 }}>
            {subtitle.trim() && (
              <span style={{ fontFamily: "'Anton', var(--font-heading)", fontSize: fitPx(subtitle, 28, course ? 420 : 500, { weight: 400, family: "Anton, sans-serif", min: 14 }), color: POSTER_BLACK, textTransform: 'uppercase', lineHeight: 1.1, whiteSpace: 'nowrap' }}>
                {subtitle}
              </span>
            )}
            {course && (
              <span className="asw-num" style={{ background: POSTER_NAVY, color: '#fff', fontWeight: 800, fontSize: 13, padding: '3px 12px', borderRadius: 999, boxShadow: POSTER_BAR_SHADOW }}>
                {course}
              </span>
            )}
          </div>
          {asOfLine.trim() && (
            <div style={{ fontWeight: 800, letterSpacing: '0.22em', fontSize: 16, color: POSTER_INK, margin: '15px 0 0', fontFamily: 'var(--font-heading)', textTransform: 'uppercase' }}>
              {asOfLine}
            </div>
          )}
          {contextLine.trim() && (
            <div style={{ fontWeight: 700, fontSize: 12.5, color: '#14365c', marginTop: 6 }}>
              {contextLine}
            </div>
          )}
          {/* flex: 1 frame — few rows stretch to fill the 4:5 canvas, many rows
              scale the table down so the poster never grows past 675 */}
          <div ref={frameRef} style={{ flex: 1, marginTop: 12, overflow: 'hidden' }}>
          {/* Flex rows, NOT a table: html-to-image broke each <td>'s navy
              background into separate blocks with white seams in the export.
              One pill background per row div cannot seam. */}
          <div ref={tableRef} style={{
            width: fit === 0 ? '100%' : `${100 / fit}%`,
            // fit 0 = natural height (measuring). Otherwise 100/fit% so the
            // scaled rows land exactly on the frame — no dead band below.
            height: fit === 0 ? undefined : `${100 / fit}%`,
            transform: fit === 0 || fit === 1 ? undefined : `scale(${fit})`,
            visibility: fit === 0 ? 'hidden' : undefined,
            transformOrigin: 'top left',
            display: 'flex', flexDirection: 'column', gap: 8,
          }}>
            <div style={{ display: 'flex', alignItems: 'stretch', background: POSTER_NAVY, borderRadius: 9, boxShadow: POSTER_BAR_SHADOW, flex: 'none' }}>
              {['RK', ...columns.map((c) => c.label.toUpperCase())].map((h, i) => (
                <div key={i} style={{
                  ...posterColFlex(i === 0 ? null : columns[i - 1]),
                  color: '#fff',
                  // each label shrinks to its own column so COUNTRY never clips
                  fontSize: fitPx(h, 12.5, (i === 0 ? 34 : posterColWidth(columns[i - 1]) || 143) - 8, { weight: 800 }),
                  letterSpacing: '0.05em',
                  fontFamily: 'var(--font-heading)', fontWeight: 800,
                  padding: '12px 3px', whiteSpace: 'nowrap', overflow: 'hidden',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                }}>{h}</div>
              ))}
            </div>
            {rows.map((r, i) => (
              <div key={i} style={{
                display: 'flex', alignItems: 'stretch', background: POSTER_NAVY, borderRadius: 9, boxShadow: POSTER_BAR_SHADOW,
                // measure pass (fit 0) needs the row's NATURAL height: with
                // flex-basis 0 every row measures 0 tall and fit stays 1
                flex: fit === 0 ? '0 0 auto' : '1 1 0', minHeight: 0,
              }}>
                <div className="asw-num" style={{ ...posterCell(), ...posterColFlex(null), fontSize: 22, fontWeight: 800, color: '#fff' }}>{i + 1}</div>
                {columns.map((c, j) => (
                  <div key={c.key} style={{
                    ...posterCell(),
                    ...posterColFlex(c),
                    borderLeft: '1px solid rgba(255,255,255,0.16)',
                    ...(c.key === 'swimmer' || c.type === 'swimmer' ? { justifyContent: 'flex-start', textAlign: 'left', paddingLeft: 10 } : {}),
                    ...(/meet|championship/i.test(c.label) ? { whiteSpace: 'normal' } : {}),
                  }}>
                    <PosterCell row={r} col={c} nameMax={nameMax} sizes={cellSizes} />
                  </div>
                ))}
              </div>
            ))}
          </div>
          </div>
        </div>
      </div>
      </div>
      </div>
    </div>
  )
}

function notifyPosterError() {
  // import kept local so html-to-image stays out of the main bundle
  try { window.alert('Could not build the image. Try again.') } catch { /* no-op */ }
}

function posterCell() {
  // background and shadow live on the ROW div: per-cell backgrounds came out
  // of html-to-image with white seams between the columns
  return {
    color: 'rgba(255,255,255,0.92)',
    padding: '8px 6px', whiteSpace: 'nowrap', overflow: 'hidden',
    display: 'flex', alignItems: 'center', justifyContent: 'center', textAlign: 'center',
  }
}

// Flex sizing for one poster column: fixed columns keep their share of the
// 500px design width, the swimmer column (and the rank column via null→34px)
// takes what the design gives it at any table width.
function posterColFlex(c) {
  const w = c ? posterColWidth(c) : 34
  return w ? { flex: `0 0 ${w / 5}%`, minWidth: 0, boxSizing: 'border-box' } : { flex: '1 1 0', minWidth: 0, boxSizing: 'border-box' }
}

/* ── The wizard page ────────────────────────────────────────────────── */

export default function Reports() {
  const [sections, setSections] = useState(null)
  const [section, setSection] = useState(null)   // section object
  const [report, setReport] = useState(null)     // report object
  const [values, setValues] = useState({})       // filter key → string
  const [result, setResult] = useState(null)     // {rows, columns, meta}
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [view, setView] = useState('table')
  const [runCount, setRunCount] = useState(0) // keys the poster so edited lines reset per run

  // Lookups shared by every filter form
  const [countries, setCountries] = useState([])
  const [events, setEvents] = useState([])
  const [championships, setChampionships] = useState([])
  const [classifications, setClassifications] = useState([])
  const [subClasses, setSubClasses] = useState([])

  useEffect(() => {
    getReportCatalogue().then((res) => setSections(res.data.sections)).catch(() => setSections([]))
    getCountries().then((res) => setCountries(list(res.data))).catch(() => {})
    getEvents().then((res) => setEvents(list(res.data))).catch(() => {})
    // 1000 = the API's max page size: the Period year list must see every meet
    getChampionships({ page_size: 1000 }).then((res) => setChampionships(list(res.data))).catch(() => {})
    getClassifications().then((res) => setClassifications(list(res.data))).catch(() => {})
  }, [])

  // sub-classifications belong to one classification: reload the list when it
  // changes and drop a sub pick that no longer applies
  const classificationValue = values.classification || ''
  useEffect(() => {
    setValues((prev) => (prev.sub_classification ? { ...prev, sub_classification: '' } : prev))
    if (!classificationValue) { setSubClasses([]); return }
    getSubClassifications(classificationValue)
      .then((res) => setSubClasses(list(res.data)))
      .catch(() => setSubClasses([]))
  }, [classificationValue])

  const eventGroups = useMemo(() => {
    const by = new Map()
    for (const ev of events) {
      if (!by.has(ev.stroke)) by.set(ev.stroke, [])
      by.get(ev.stroke).push(ev)
    }
    return [...by.entries()].map(([stroke, evs]) => ({ stroke, events: evs }))
  }, [events])
  const lookups = { countries, eventGroups, championships, classifications, subClasses }
  // Season years for the Period filter, newest first, from the meets we hold
  // (the championships API formats dates DD/MM/YYYY, so the year is the tail)
  const years = useMemo(() => [...new Set(
    championships.map((c) => (c.date || '').slice(-4)).filter((y) => /^\d{4}$/.test(y)),
  )].sort().reverse(), [championships])

  const step = result ? 2 : section ? 1 : 0

  const pickSection = (s) => {
    setSection(s); setResult(null); setError(''); setView('table')
    // Hick's Law: a single question needs no second choice
    setReport(s.reports.length === 1 ? s.reports[0] : null)
    setValues(s.reports.length === 1 ? defaults(s.reports[0]) : {})
  }
  const pickReport = (r) => { setReport(r); setValues(defaults(r)); setResult(null); setError('') }
  const defaults = (r) => Object.fromEntries(
    r.filters.filter((f) => f.type === 'limit').map((f) => [f.key, '10']))

  const setValue = (key, v) => setValues((prev) => ({ ...prev, [key]: v }))

  const missing = report ? report.filters.filter((f) => f.required && !values[f.key]) : []

  const run = () => {
    if (!report || missing.length) return
    setRunning(true); setError('')
    const params = Object.fromEntries(Object.entries(values).filter(([, v]) => v !== ''))
    runReport(report.section, report.id, params)
      .then((res) => { setResult(res.data); setRunCount((c) => c + 1) })
      .catch((err) => setError(err.response?.data?.error || 'Could not run this report.'))
      .finally(() => setRunning(false))
  }

  const filterSummary = useMemo(() => {
    if (!report) return ''
    const parts = []
    for (const f of report.filters) {
      const v = values[f.key]
      if (!v) continue
      if (f.type === 'event') { const ev = events.find((e) => String(e.id) === v); if (ev) parts.push(ev.name) }
      else if (f.type === 'gender') parts.push(v === 'M' ? 'Men' : 'Women')
      else if (f.type === 'pool') parts.push(v)
      else if (f.type === 'country') parts.push(v)
      else if (f.type === 'barrier') parts.push(`Under ${v}`)
      else if (f.type === 'limit') parts.push(`Top ${v}`)
      else if (f.type === 'championship') { const c = championships.find((x) => String(x.id) === v); if (c) parts.push(c.name) }
      else if (f.key === 'age_max') parts.push(values.age_min ? `Ages ${values.age_min}–${v}` : `U${v}`)
      else if (f.key === 'age_min') { if (!values.age_max) parts.push(`Age ${v}+`) }
      else if (f.key === 'date_from') {
        const sameYear = v.endsWith('-01-01') && values.date_to === `${v.slice(0, 4)}-12-31`
        parts.push(sameYear ? v.slice(0, 4) : `from ${formatDate(v)}`)
      } else if (f.key === 'date_to') {
        const from = values.date_from || ''
        const sameYear = from.endsWith('-01-01') && v === `${from.slice(0, 4)}-12-31`
        if (!sameYear) parts.push(`to ${formatDate(v)}`)
      }
      else if (f.type === 'classification') { const c = classifications.find((x) => String(x.id) === v); if (c) parts.push(c.name) }
      else if (f.type === 'sub_classification') { const c = subClasses.find((x) => String(x.id) === v); if (c) parts.push(c.name) }
    }
    return parts.join(' · ')
  }, [report, values, events, classifications, subClasses, championships])

  if (sections === null) return <Loading label="Loading report catalogue" />

  return (
    <div style={{ paddingBottom: 48 }}>
      <PageHead kicker="Analytics" title="Reports"
        sub="Pick a section, choose a question, set the filters — every answer comes straight from the results database." />
      <div style={{ padding: '18px 32px 0' }}>
      <Stepper steps={STEPS} current={step} />

      {/* ── Step 1: sections ─────────────────────────────────────── */}
      {step === 0 && (
        <>
          <h2 style={{ fontFamily: 'var(--font-heading)', fontSize: 24, margin: '18px 0 4px' }}>Choose a report section</h2>
          <p style={{ color: 'var(--color-neutral-700)', margin: '0 0 16px' }}>
            {sections.reduce((n, s) => n + s.reports.length, 0)} reports across {sections.length} sections.
          </p>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 14 }}>
            {sections.map((s) => {
              const Icon = SECTION_ICONS[s.id] || BarChart3
              return (
                <button key={s.id} type="button" className="qs-box" onClick={() => pickSection(s)}
                  style={{ cursor: 'pointer', textAlign: 'left', width: '100%' }}>
                  <span className="qs-box-ic"><Icon size={30} strokeWidth={1.6} aria-hidden="true" /></span>
                  <span className="qs-box-body">
                    <span style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 19, color: '#fff' }}>{s.title}</span>
                    <span style={{ fontSize: 12.5, color: 'rgba(255,255,255,0.75)' }}>{s.blurb}</span>
                    <span className="asw-num" style={{ fontSize: 11, fontWeight: 700, color: 'rgba(255,255,255,0.6)' }}>
                      {s.reports.length} report{s.reports.length === 1 ? '' : 's'}
                    </span>
                  </span>
                </button>
              )
            })}
          </div>
        </>
      )}

      {/* ── Step 2: question + filters ───────────────────────────── */}
      {step === 1 && section && (
        <>
          <button type="button" className="btn btn-secondary" style={{ marginBottom: 14 }}
            onClick={() => { setSection(null); setReport(null) }}>
            <ArrowLeft size={15} aria-hidden="true" /> All sections
          </button>

          {section.reports.length > 1 && (
            <div style={{ display: 'grid', gap: 8, marginBottom: 18 }}>
              {section.reports.map((r) => (
                <button key={r.id} type="button" onClick={() => pickReport(r)}
                  style={{
                    textAlign: 'left', padding: '12px 14px', cursor: 'pointer',
                    border: `2px solid ${report?.id === r.id ? 'var(--color-accent-800)' : 'var(--color-divider)'}`,
                    background: report?.id === r.id ? 'color-mix(in srgb, var(--color-accent-800) 7%, transparent)' : 'transparent',
                  }}>
                  <div style={{ fontWeight: 700, fontSize: 15 }}>{r.title}</div>
                  <div style={{ fontSize: 13, color: 'var(--color-neutral-700)' }}>{r.desc}</div>
                </button>
              ))}
            </div>
          )}

          {report && (
            <div style={{ border: '1px solid var(--color-divider)', padding: '18px 18px 20px' }}>
              <div style={{ fontSize: 12, fontWeight: 800, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--color-accent-800)' }}>
                {section.title}
              </div>
              <h2 style={{ fontFamily: 'var(--font-heading)', fontSize: 22, margin: '2px 0 0' }}>{report.title}</h2>
              <p style={{ margin: '4px 0 16px', color: 'var(--color-neutral-700)', fontSize: 14 }}>{report.desc}</p>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(230px, 1fr))', gap: '14px 18px' }}>
                {collapsePairs(report.filters).map((f) => (
                  <label key={`${report.id}:${f.key}`} style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 12.5, fontWeight: 700, color: 'var(--color-neutral-700)' }}>
                    <span>{f.label}{f.required && <span style={{ color: 'var(--color-accent-800)' }}> *</span>}</span>
                    {f.type === 'age_group' ? <AgeGroupFilter values={values} onChange={setValue} />
                      : f.type === 'period' ? <PeriodFilter values={values} onChange={setValue} years={years} />
                        : <FilterInput f={f} value={values[f.key] ?? ''} onChange={setValue} lookups={lookups} />}
                  </label>
                ))}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 20 }}>
                <button type="button" className="btn btn-primary" style={{ height: 44, padding: '0 22px', fontWeight: 700 }}
                  disabled={running || missing.length > 0} onClick={run}>
                  {running ? 'Running…' : 'Show result'}
                </button>
                {missing.length > 0 && (
                  <span style={{ fontSize: 13, color: 'var(--color-neutral-700)' }}>
                    Required: {missing.map((f) => f.label).join(', ')}
                  </span>
                )}
                {error && <span role="alert" style={{ fontSize: 13, color: 'var(--asw-live, #b4232a)', fontWeight: 600 }}>{error}</span>}
              </div>
            </div>
          )}
        </>
      )}

      {/* ── Step 3: answer ───────────────────────────────────────── */}
      {step === 2 && result && (
        <>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 14 }}>
            <button type="button" className="btn btn-secondary" onClick={() => setResult(null)}>
              <ArrowLeft size={15} aria-hidden="true" /> Change filters
            </button>
            <Seg options={[{ value: 'table', label: 'Table' }, { value: 'poster', label: 'Poster' }]}
              value={view} onChange={setView} />
            <button type="button" className="btn btn-secondary" style={{ marginLeft: 'auto' }}
              onClick={() => downloadCsv(
                `arabswim-${report.section}-${report.id}.csv`,
                result.columns.map((c) => c.label),
                result.rows.map((r) => result.columns.map((c) => cellValue(r, c))),
              )}>
              <Download size={15} aria-hidden="true" /> CSV
            </button>
          </div>

          <div style={{ marginBottom: 12 }}>
            <div style={{ fontSize: 12, fontWeight: 800, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--color-accent-800)' }}>
              {section?.title} report
            </div>
            <h2 style={{ fontFamily: 'var(--font-heading)', fontSize: 24, margin: '2px 0 0' }}>{report.title}</h2>
            {filterSummary && <div style={{ fontWeight: 600, fontSize: 14, color: 'var(--color-neutral-700)', marginTop: 2 }}>{filterSummary}</div>}
          </div>

          {result.rows.length === 0 ? (
            <Empty label="No results for these filters" hint="Loosen a filter and run it again." />
          ) : view === 'poster' ? (
            <AnswerPoster key={`${report.section}:${report.id}:${runCount}`}
              report={report} rows={result.rows} columns={result.columns}
              meta={result.meta} filterSummary={filterSummary}
              values={values} events={events}
              countries={countries} classifications={classifications} championships={championships} />
          ) : report.section === 'swimmers' && report.id === 'profile' ? (
            <SwimmerProfileCard rows={result.rows} meta={result.meta} />
          ) : (
            <AnswerTable columns={result.columns} rows={result.rows} />
          )}

          {/* Deck page 10 hard requirement: every answer carries its provenance */}
          <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', marginTop: 14, fontSize: 12.5, color: 'var(--color-neutral-700)' }}>
            <span><strong>Source:</strong> {result.meta.source}</span>
            <span><strong>Coverage:</strong> {result.meta.coverage}</span>
            {result.meta.updated && <span><strong>Updated:</strong> {formatDate(result.meta.updated)}</span>}
          </div>
        </>
      )}
      </div>
    </div>
  )
}
