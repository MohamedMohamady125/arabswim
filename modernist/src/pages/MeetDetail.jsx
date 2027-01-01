import React, { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  getChampionship, getChampionshipStats, getChampionshipResults,
  getMostImproved, getChampionshipComparison, updateResult, deleteResult,
  getMeetProgram, updateChampionship, deleteChampionship, getClassifications, getSubClassifications,
  getRecordsBroken, addChampionshipResult, getQuickStats, getChampionships, getHeadToHead,
  getMeetLive, finishLiveMeet, applyTC, uploadBulletin, swapNames, quickImport,
} from '../api/championships'
import { getCountries, getEvents, getFinaPointsPreview } from '../api/core'
import { searchSwimmers } from '../api/swimmers'
import MeetProgramEditor from '../components/MeetProgramEditor'
import { DragDropMeetProgramEditor } from '../components/DragDropProgramEditor'
import { CropUpload } from '../components/ImageCropper'
import QuickStatsView, { SectionBar, Panel } from '../components/QuickStatsView'
import { getMedals, getMedalSummary, getMedalClubSummary, getMedalSwimmerSummary } from '../api/medals'
import Flag from '../components/Flag'
import MeetGallery from '../components/meets/MeetGallery'
import AthleteMeetCard from '../components/meets/AthleteMeetCard'
import { Loading, notify, Empty, Seg, MedalIcon, BackLink, ShowMore } from '../components/ui'
import MedalStandings from '../components/MedalStandings'
import { useAuth } from '../context/AuthContext'
import { nameTie, formatDate, formatDateRange, formatNumber, mediaUrl, parseTime, POOL_TYPES, nameInitials, normCategory, byAgeCategory, displayCategory, poolLabel, formatPoints, siteToday } from '../utils'
import { splitTimeToCs, csToSplitTime } from '../components/swimmer/SplitsBreakdown'
import Pic from '../components/Pic'

const val = (r) => (r.status === 'fulfilled' ? r.value.data : null)
const list = (d) => (Array.isArray(d) ? d : d?.results || [])

// A failed fetch is not "no data": say it failed and offer the way out
// (Paradox of the Active User — the next step is in the message itself).
function LoadFailed({ what = 'This section', onRetry }) {
  return (
    <Empty label={`${what} could not be loaded`} hint="Check your connection and try again.">
      {onRetry && <button type="button" className="btn btn-secondary" onClick={onRetry}>Try again</button>}
    </Empty>
  )
}

// Jakob's Law: a clickable row/card acts like a link from the keyboard too
// (Enter/Space; keys bubbling up from links and buttons inside are ignored).
const rowLink = (fn, role = 'link') => (fn ? {
  role, tabIndex: 0, onClick: fn,
  onKeyDown: (e) => {
    if (e.target !== e.currentTarget || (e.key !== 'Enter' && e.key !== ' ')) return
    e.preventDefault()
    fn(e)
  },
} : {})

// Plain-words message from an API error body (never raw JSON)
const apiMsg = (d, fallback) => {
  if (!d) return fallback
  if (typeof d === 'string') return d.length < 200 ? d : fallback
  const k = Object.keys(d)[0]
  const v = k ? d[k] : null
  const text = Array.isArray(v) ? v[0] : v
  if (typeof text !== 'string') return fallback
  return ['detail', 'error', 'non_field_errors'].includes(k) ? text : `${k.replace(/_/g, ' ')}: ${text}`
}

// Round display order: finals first, then consolation, prelims, heats.
// Swim-offs ("Barrage") come AFTER Heats (boss rule 2026-11-04), and any
// unmapped round name sorts last instead of first (indexOf -1).
const ROUND_ORDER = ['Finals', 'Consolation', 'Final C', 'Final D', 'Junior Final', 'Semifinals', 'Semis', 'Prelims', 'Heats', 'Swim-off', '']
const roundIdx = (r) => {
  const key = /barrage/i.test(r || '') ? 'Swim-off' : r
  const i = ROUND_ORDER.indexOf(key)
  return i === -1 ? ROUND_ORDER.length : i
}
const roundLabel = (r, allRounds) => {
  if (!r) return 'Timed Finals'
  if (r === 'Finals') {
    // Only call it "Final A" when there's also a B/C/D final
    const hasMultipleFinals = allRounds && allRounds.some((x) =>
      x === 'Consolation' || x === 'Final C' || x === 'Final D')
    return hasMultipleFinals ? 'Final A' : 'Final'
  }
  if (r === 'Consolation') return 'Final B'
  if (r === 'Final C') return 'Final C'
  if (r === 'Final D') return 'Final D'
  if (r === 'Swim-off' || /barrage/i.test(r)) return 'Swim-off'
  if (r === 'Semifinals' || r === 'Semis') return 'Semi-Final'
  if (r === 'Junior Final') return 'Junior Final'
  if (r === 'Prelims' || r === 'Heats') return 'Heats'
  return r
}

const GENDER_LABEL = { M: 'Men', F: 'Women', X: 'Mixed' }

// Imported forfeits/DQs keep the federation file's own wording in the data
// ("Frf n.d.", "Disqual.", "Abandon"). Jakob's Law: on screen every meet
// shows the same short code (DNS / DQ / DNF) and the source wording stays
// one hover away. Unknown wording is shown as it is.
const STATUS_CODES = [
  [/^(frf|forf|dns|abs)/i, 'DNS', 'Did not start'],
  [/^(dis|dsq|dq)/i, 'DQ', 'Disqualified'],
  [/^(aband|dnf)/i, 'DNF', 'Did not finish'],
  [/^tld/i, 'TLD', 'Time limit exceeded'],
  [/^(h\.?\s?c|exh)/i, 'HC', 'Hors concours'],
]
const statusCode = (raw) => {
  const text = String(raw || '').trim()
  if (!text) return null
  const hit = STATUS_CODES.find(([re]) => re.test(text))
  if (!hit) return { code: text, title: undefined }
  const [, code, meaning] = hit
  return { code, title: text.toUpperCase() === code ? meaning : `${meaning} — in the results file: “${text}”` }
}
const StatusCode = ({ raw, className = 'text-muted' }) => {
  const st = statusCode(raw)
  return st ? <span className={className} title={st.title}>{st.code}</span> : <span className={className}>—</span>
}

// Some sources omit the final split (e.g. an 800 recorded only to 700).
// When the official total sits about one lap beyond the last split, append
// a synthetic finish split so the strip reads the full race.
function withFinishSplit(splits, totalCs) {
  if (!totalCs || !splits || splits.length < 2) return splits || []
  const parsed = splits.map((s) => ({ distance: s.distance, cs: splitTimeToCs(s.time) }))
  if (parsed.some((s) => s.cs == null || s.distance == null)) return splits
  const last = parsed[parsed.length - 1]
  const step = last.distance - parsed[parsed.length - 2].distance
  if (step <= 0) return splits
  const sum = parsed.reduce((a, s) => a + s.cs, 0)
  // Whichever interpretation lands closer to the official total wins
  const cumulative = Math.abs(last.cs - totalCs) <= Math.abs(sum - totalCs)
  const lastCum = cumulative ? last.cs : sum
  const finishLap = totalCs - lastCum
  const avgLap = lastCum / parsed.length
  if (finishLap <= avgLap * 0.3 || finishLap >= avgLap * 2) return splits
  return [...splits, {
    distance: last.distance + step,
    time: csToSplitTime(cumulative ? totalCs : finishLap),
  }]
}

// Long names ellipsize instead of stretching the column
// names in the standard header blue (site-wide blue rule, 2026-10-29), same font
const NAME_ELLIPSIS = { minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: 'var(--color-accent-900)', fontWeight: 700, letterSpacing: '-0.01em' }

function SwimmerLink({ swimmerId, detail, resultNationality, isNational = true }) {
  // Relay teams are clubs at national meets but COUNTRIES at international
  // ones (GCC, Arab, …) — never label a national team as a club there.
  const isCountryTeam = detail?.is_relay_team && !isNational
  // Per-result nationality (from the time of the swim) takes precedence
  // over the swimmer's current nationality
  const nat = resultNationality || detail?.nationality_detail
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, flex: '1 1 auto' }}>
      <Flag code={nat?.code} name={nat?.name} />
      {detail?.is_relay_team ? (
        // Relay-team placeholders aren't swimmers — no profile to open
        <>
          <span style={NAME_ELLIPSIS}>{detail?.name}</span>
        </>
      ) : (
        <Link to={`/swimmers/${swimmerId}`} style={{ color: 'inherit', textDecoration: 'none', ...NAME_ELLIPSIS }}>{detail?.name}</Link>
      )}
    </div>
  )
}

// Meet-page header artwork: the meet's own logo/photo when uploaded,
// otherwise the ArabSwim logo on a navy tile (the list page keeps flags).
function MeetLogo({ photo, name }) {
  const [failed, setFailed] = useState(false)
  const base = { width: 72, alignSelf: 'stretch', minHeight: 72, flex: 'none', border: '1px solid var(--color-divider)' }
  if (photo && !failed) {
    return (
      // the tile takes the picture's own shape (fixed height, width follows), so nothing is cut
      <Pic kind="meet" w={192} eager fill={false} src={photo} alt={name || ''} onError={() => setFailed(true)}
        style={{ height: 96, width: 'auto', maxWidth: 'min(200px, 40vw)', flex: 'none', border: '1px solid var(--color-divider)', background: '#fff' }} />
    )
  }
  return (
    <span style={{
      ...base, display: 'flex', alignItems: 'center', justifyContent: 'center',
      background: 'var(--color-accent-800)', borderColor: 'var(--color-accent-800)',
    }}>
      <img src="/logo.png" alt="ArabSwim" style={{ width: 48, height: 48, objectFit: 'contain' }} />
    </span>
  )
}

// Fixed-size round club logo; falls back to an initials monogram so every
// row in the club tally stays perfectly aligned.
function ClubLogo({ logo, name, size = 26 }) {
  const [failed, setFailed] = useState(false)
  const initials = nameInitials(name)
  const base = {
    width: size, height: size, flex: 'none', borderRadius: '50%',
    border: '1px solid var(--color-neutral-300)',
  }
  if (logo && !failed) {
    return (
      <Pic kind="logo" round w={96} src={logo} width={size} height={size}
        onError={() => setFailed(true)}
        style={{ ...base, background: '#fff' }} />
    )
  }
  return (
    <span style={{
      ...base, display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
      fontSize: size * 0.38, fontWeight: 700, letterSpacing: '.02em',
      background: 'var(--color-neutral-200)', color: 'var(--color-neutral-700)',
    }}>{initials}</span>
  )
}

/* ── Admin: add one manual result from inside the results tab ── */
function AddResultModal({ meetId, defaultEventId, openWaterMode = false, onClose, onAdded }) {
  const [query, setQuery] = useState('')
  const [options, setOptions] = useState([])
  const [swimmer, setSwimmer] = useState(null)
  const [allEvents, setAllEvents] = useState([])
  const [form, setForm] = useState({
    event: defaultEventId ? String(defaultEventId) : '',
    time: '', fina: '', team: '', category: '', round_type: 'Finals', medal: '', open_medal: '',
  })
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const searchDebounce = React.useRef(null)
  const finaDebounce = React.useRef(null)

  useEffect(() => {
    getEvents().then((r) => {
      let evs = Array.isArray(r.data) ? r.data : r.data?.results || []
      // Open-water mode only lists the open-water events so the admin can't
      // accidentally file an OW swim under a pool event (and vice versa).
      if (openWaterMode) evs = evs.filter((e) => e.stroke === 'Open Water')
      setAllEvents(evs)
    }).catch(() => {})
  }, [openWaterMode])

  const search = (q) => {
    setQuery(q)
    clearTimeout(searchDebounce.current)
    if (q.length < 2) { setOptions([]); return }
    searchDebounce.current = setTimeout(() => {
      searchSwimmers(q).then((r) => setOptions(Array.isArray(r.data) ? r.data : [])).catch(() => setOptions([]))
    }, 300)
  }

  // FINA points auto-fill from time + event + swimmer sex
  useEffect(() => {
    clearTimeout(finaDebounce.current)
    const cs = form.time ? parseTime(form.time) : null
    if (!cs || !form.event) return
    finaDebounce.current = setTimeout(() => {
      getFinaPointsPreview({ time_cs: cs, event: form.event, gender: swimmer?.sex || 'M' })
        .then((r) => { if (r.data.points > 0) setForm((f) => ({ ...f, fina: String(r.data.points) })) })
        .catch(() => {})
    }, 400)
  }, [form.time, form.event, swimmer]) // eslint-disable-line react-hooks/exhaustive-deps

  const submit = async () => {
    const cs = parseTime(form.time)
    if (!swimmer || !form.event || !cs) {
      setError('Swimmer, event and a valid time are required (e.g. 1:02.30)')
      return
    }
    setSaving(true)
    setError('')
    try {
      await addChampionshipResult(meetId, {
        swimmer: swimmer.id,
        event: form.event,
        time_centiseconds: cs,
        team: (form.team || '').trim(),
        category: (form.category || '').trim(),
        round_type: form.round_type || '',
        fina_points: form.fina ? parseInt(form.fina) : null,
        medal: form.medal || '',
        open_medal: form.open_medal || '',
      })
      onAdded()
    } catch (err) {
      const d = err.response?.data
      setError(apiMsg(d, 'Could not add result'))
      setSaving(false)
    }
  }

  const medalSelect = (label, key) => (
    <div className="field">
      <label htmlFor="meet-f1">{label}</label>
      <select id="meet-f1" className="select" value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })}>
        <option value="">No medal</option>
        <option value="GOLD">Gold</option>
        <option value="SILVER">Silver</option>
        <option value="BRONZE">Bronze</option>
      </select>
    </div>
  )

  return (
    <div
      onClick={onClose}
      style={{ position: 'fixed', inset: 0, background: 'rgba(8, 24, 44, 0.6)', zIndex: 100, display: 'flex', alignItems: 'flex-start', justifyContent: 'center', padding: '48px 16px', overflowY: 'auto' }}
    >
      <div role="dialog" aria-modal="true" aria-label={openWaterMode ? 'Add open water result' : 'Add result'} onClick={(e) => e.stopPropagation()} style={{ background: 'var(--color-bg)', width: 520, maxWidth: '100%', borderTop: '4px solid var(--color-box-top)' }}>
        <div className="rule-b" style={{ padding: '16px 24px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <h4 style={{ margin: 0 }}>{openWaterMode ? 'Add Open Water Result' : 'Add Result'}</h4>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close" title="Close">×</button>
        </div>
        <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 12 }}>
          {error && <div role="alert" style={{ border: '1px solid var(--asw-slow)', color: 'var(--asw-slow)', padding: '8px 12px', fontSize: 13 }}>{error}</div>}
          <div className="field">
            <label>Swimmer *</label>
            {swimmer ? (
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, background: 'var(--color-accent-100)', padding: '8px 12px' }}>
                <span style={{ flex: 1, fontWeight: 700, fontSize: 13 }}>
                  {swimmer.name}
                  <span className="text-muted" style={{ fontWeight: 400, marginLeft: 8, fontSize: 12 }}>
                    {swimmer.nationality_detail?.name || ''} · {swimmer.sex}
                  </span>
                </span>
                <button className="btn btn-secondary" onClick={() => setSwimmer(null)}>Change</button>
              </div>
            ) : (
              <div style={{ position: 'relative' }}>
                <input className="input" type="text" aria-label="Search swimmers by name" autoComplete="off" placeholder="Search swimmers by name…" value={query} onChange={(e) => search(e.target.value)} />
                {options.length > 0 && (
                  <div style={{ position: 'absolute', zIndex: 10, width: '100%', background: 'var(--color-bg)', border: '1px solid var(--color-divider)', marginTop: 2, boxShadow: 'var(--shadow-md)', maxHeight: 200, overflowY: 'auto' }}>
                    {options.map((s) => (
                      <button key={s.id} type="button"
                        style={{ width: '100%', textAlign: 'left', padding: '8px 12px', border: 0, cursor: 'pointer', background: 'transparent', font: 'inherit', fontSize: 13, display: 'flex', justifyContent: 'space-between', gap: 12 }}
                        onClick={() => { setSwimmer(s); setOptions([]); setQuery('') }}>
                        <span style={{ fontWeight: 600 }}>{s.name}</span>
                        <span className="text-muted" style={{ fontSize: 12 }}>{s.nationality_detail?.name || ''} · {s.sex}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
          <div className="field">
            <label htmlFor="meet-f2">Event *</label>
            <select id="meet-f2" className="select" value={form.event} onChange={(e) => setForm({ ...form, event: e.target.value })}>
              <option value="">Select event</option>
              {allEvents.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
            </select>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <div className="field">
              <label htmlFor="meet-f3">{openWaterMode ? 'Time * (e.g. 1:52:34.10)' : 'Time * (e.g. 1:02.30)'}</label>
              <input id="meet-f3" className="input asw-num" type="text" placeholder={openWaterMode ? 'H:MM:SS.hh' : '0:00.00'} value={form.time}
                onChange={(e) => setForm({ ...form, time: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="meet-f4">FINA (auto)</label>
              <input id="meet-f4" className="input asw-num" type="number" value={form.fina}
                style={{ background: 'var(--color-accent-100)', fontWeight: 600 }}
                onChange={(e) => setForm({ ...form, fina: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="meet-f5">Team / club</label>
              <input id="meet-f5" className="input" type="text" value={form.team} onChange={(e) => setForm({ ...form, team: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="meet-f6">Round</label>
              <select id="meet-f6" className="select" value={form.round_type} onChange={(e) => setForm({ ...form, round_type: e.target.value })}>
                <option value="Finals">Final A</option>
                <option value="Consolation">Final B</option>
                <option value="Final C">Final C</option>
                <option value="Final D">Final D</option>
                <option value="Junior Final">Junior Final</option>
                <option value="Semifinals">Semi-Final</option>
                <option value="Swim-off">Swim-off</option>
                <option value="Heats">Heats</option>
                <option value="Prelims">Prelims</option>
                <option value="">Unknown</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="meet-f7">Category (optional)</label>
              <input id="meet-f7" className="input" type="text" placeholder="e.g. Cadets" value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })} />
            </div>
            {medalSelect('Medal — category podium', 'medal')}
            {medalSelect('Medal — open / TC podium', 'open_medal')}
          </div>
          <div className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>
            Double-podium meets can award both: pick a category medal and an open (TC) medal for the same swim.
          </div>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 4 }}>
            <button className="btn btn-secondary" onClick={onClose}>Cancel</button>
            <button className="btn btn-primary" disabled={saving} onClick={submit}>{saving ? 'Adding…' : 'Add result'}</button>
          </div>
        </div>
      </div>
    </div>
  )
}

/* ── Admin: full edit of one result — everything except FINA points,
      which are always recomputed automatically from time + event ── */
function EditResultModal({ result, isRelay, onClose, onSaved }) {
  const [allEvents, setAllEvents] = useState([])
  const [query, setQuery] = useState('')
  const [options, setOptions] = useState([])
  const [swimmer, setSwimmer] = useState(result.swimmer_detail || null)
  const [form, setForm] = useState(() => ({
    event: String(result.event),
    round_type: result.round_type || '',
    category: result.category || '',
    team: result.team || '',
    time: result.formatted_time || '',
    age: result.age_at_competition != null ? String(result.age_at_competition) : '',
    original_rank: result.original_rank != null ? String(result.original_rank) : '',
    hc: result.is_hc ? (result.hc_type || 'HC') : '',
    is_manual: !!result.is_manual,
    // Whether the (first) entered relay swimmer swam the first leg — only then
    // does their split count as an individual time. Default true unless the
    // stored leg was explicitly marked as not-first.
    firstLeg: result.relay_swimmers?.[0]?.first_leg !== false,
    splitsText: (result.splits || []).map((s) => `${s.distance} ${s.time}`).join('\n'),
    relayText: (result.relay_swimmers || []).map((s) => `${s.name}${s.split_time ? ` | ${s.split_time}` : ''}`).join('\n'),
  }))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const searchDebounce = React.useRef(null)

  useEffect(() => {
    getEvents().then((r) => setAllEvents(Array.isArray(r.data) ? r.data : r.data?.results || [])).catch(() => {})
  }, [])

  const search = (q) => {
    setQuery(q)
    clearTimeout(searchDebounce.current)
    if (q.length < 2) { setOptions([]); return }
    searchDebounce.current = setTimeout(() => {
      searchSwimmers(q).then((r) => setOptions(Array.isArray(r.data) ? r.data : [])).catch(() => setOptions([]))
    }, 300)
  }

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }))
  const TIME_RE = /^\d{1,2}:\d{2}\.\d{2}$|^\d{1,3}\.\d{2}$/

  const submit = async () => {
    const cs = parseTime(form.time)
    if (!cs) { setError('Invalid time — use 1:02.34 or 28.75'); return }

    const payload = {
      event: form.event,
      round_type: form.round_type,
      category: (form.category || '').trim(),
      team: (form.team || '').trim(),
      time_centiseconds: cs,
      age_at_competition: form.age === '' ? null : parseInt(form.age),
      original_rank: form.original_rank === '' ? null : parseInt(form.original_rank),
      is_hc: !!form.hc,
      hc_type: form.hc || '',
      is_manual: form.is_manual,
    }
    if (swimmer?.id) payload.swimmer = swimmer.id

    if (isRelay) {
      const legs = form.relayText.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
        const [name, time] = l.split('|').map((p) => p.trim())
        if (time && !TIME_RE.test(time)) return null
        return { name: name || '', split_time: time || '' }
      })
      if (legs.some((l) => l === null)) { setError('Relay legs: use "Name | 1:03.63" — one swimmer per line'); return }
      // Mark the first leg so records/rankings know whether the entered
      // swimmer swam first (standing start → counts as an individual time).
      if (legs.length) legs[0] = { ...legs[0], first_leg: form.firstLeg }
      payload.relay_swimmers = legs.length ? legs : null
    } else {
      const splits = form.splitsText.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
        const m = l.match(/^(\d+)\s*m?\s+(\S+)$/)
        if (!m || !TIME_RE.test(m[2])) return null
        return { distance: parseInt(m[1]), time: m[2] }
      })
      if (splits.some((s) => s === null)) { setError('Splits: use "50 31.36" (distance then cumulative time), one per line'); return }
      payload.splits = splits.length ? splits : null
    }

    setSaving(true)
    setError('')
    try {
      await updateResult(result.id, payload)
      onSaved()
    } catch (err) {
      const d = err.response?.data
      setError(apiMsg(d, 'Could not save the result'))
      setSaving(false)
    }
  }

  return (
    <div
      onClick={onClose}
      style={{ position: 'fixed', inset: 0, background: 'rgba(8, 24, 44, 0.6)', zIndex: 100, display: 'flex', alignItems: 'flex-start', justifyContent: 'center', padding: '48px 16px', overflowY: 'auto' }}
    >
      <div role="dialog" aria-modal="true" aria-label="Edit result" onClick={(e) => e.stopPropagation()} style={{ background: 'var(--color-bg)', width: 560, maxWidth: '100%', borderTop: '4px solid var(--color-box-top)' }}>
        <div className="rule-b" style={{ padding: '16px 24px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <h4 style={{ margin: 0 }}>Edit Result</h4>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close" title="Close">×</button>
        </div>
        <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 12 }}>
          {error && <div role="alert" style={{ border: '1px solid var(--asw-slow)', color: 'var(--asw-slow)', padding: '8px 12px', fontSize: 13 }}>{error}</div>}
          <div className="field">
            <label>{isRelay ? 'Relay team (placeholder swimmer)' : 'Swimmer'}</label>
            {swimmer ? (
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, background: 'var(--color-accent-100)', padding: '8px 12px' }}>
                <span style={{ flex: 1, fontWeight: 700, fontSize: 13 }}>
                  {swimmer.name}
                  <span className="text-muted" style={{ fontWeight: 400, marginLeft: 8, fontSize: 12 }}>
                    {swimmer.nationality_detail?.name || ''}{swimmer.sex ? ` · ${swimmer.sex}` : ''}
                  </span>
                </span>
                {!isRelay && <button className="btn btn-secondary" onClick={() => setSwimmer(null)}>Change</button>}
              </div>
            ) : (
              <div style={{ position: 'relative' }}>
                <input className="input" type="text" aria-label="Search swimmers by name" autoComplete="off" placeholder="Search swimmers by name…" value={query} onChange={(e) => search(e.target.value)} />
                {options.length > 0 && (
                  <div style={{ position: 'absolute', zIndex: 10, width: '100%', background: 'var(--color-bg)', border: '1px solid var(--color-divider)', marginTop: 2, boxShadow: 'var(--shadow-md)', maxHeight: 200, overflowY: 'auto' }}>
                    {options.map((s) => (
                      <button key={s.id} type="button"
                        style={{ width: '100%', textAlign: 'left', padding: '8px 12px', border: 0, cursor: 'pointer', background: 'transparent', font: 'inherit', fontSize: 13, display: 'flex', justifyContent: 'space-between', gap: 12 }}
                        onClick={() => { setSwimmer(s); setOptions([]); setQuery('') }}>
                        <span style={{ fontWeight: 600 }}>{s.name}</span>
                        <span className="text-muted" style={{ fontSize: 12 }}>{s.nationality_detail?.name || ''} · {s.sex}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <div className="field" style={{ gridColumn: '1 / -1' }}>
              <label htmlFor="meet-f8">Event</label>
              <select id="meet-f8" className="select" value={form.event} onChange={set('event')}>
                {allEvents.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="meet-f9">Time (e.g. 1:02.30)</label>
              <input id="meet-f9" className="input asw-num" type="text" value={form.time} onChange={set('time')} />
            </div>
            <div className="field">
              <label htmlFor="meet-f10">Round</label>
              <select id="meet-f10" className="select" value={form.round_type} onChange={set('round_type')}>
                <option value="">Unknown</option>
                <option value="Finals">Finals</option>
                <option value="Semifinals">Semi-Final</option>
                <option value="Prelims">Prelims</option>
                <option value="Heats">Heats</option>
                <option value="Consolation">Consolation (Final B)</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="meet-f11">Team / club</label>
              <input id="meet-f11" className="input" type="text" value={form.team} onChange={set('team')} />
            </div>
            <div className="field">
              <label htmlFor="meet-f12">Category</label>
              <input id="meet-f12" className="input" type="text" placeholder="e.g. Cadets" value={form.category} onChange={set('category')} />
            </div>
            <div className="field">
              <label htmlFor="meet-f13">Age at competition</label>
              <input id="meet-f13" className="input asw-num" type="number" value={form.age} onChange={set('age')} />
            </div>
            <div className="field">
              <label htmlFor="meet-f14">Original rank (from PDF)</label>
              <input id="meet-f14" className="input asw-num" type="number" value={form.original_rank} onChange={set('original_rank')} />
            </div>
            <div className="field">
              <label htmlFor="meet-f15">Ranking status</label>
              <select id="meet-f15" className="select" value={form.hc} onChange={set('hc')}>
                <option value="">Ranked normally</option>
                <option value="HC">HC — hors concours</option>
                <option value="TLD">TLD — time limit exceeded</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="meet-f16">FINA points</label>
              <input id="meet-f16" className="input asw-num" value={result.fina_points ?? '—'} disabled title="Recomputed automatically from time and event" />
            </div>
          </div>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' }}>
            <input type="checkbox" checked={form.is_manual} onChange={(e) => setForm((f) => ({ ...f, is_manual: e.target.checked }))} />
            Manual result — excluded from automatic medal awards
          </label>
          {isRelay ? (
            <div className="field">
              <label htmlFor="meet-f17">Relay legs — one per line: Name | leg time (time optional)</label>
              <textarea id="meet-f17" className="input" rows={4} value={form.relayText} onChange={set('relayText')}
                placeholder={'Abdallah TARAWNEH | 1:03.63\nHaya AL MASSARWEH | 1:09.79'} style={{ fontFamily: 'var(--font-mono, monospace)', fontSize: 13 }} />
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer', marginTop: 8 }}>
                <input type="checkbox" checked={form.firstLeg} onChange={(e) => setForm((f) => ({ ...f, firstLeg: e.target.checked }))} />
                First leg (standing start) — counts as an individual time in records &amp; rankings. Uncheck for a flying-start later leg.
              </label>
            </div>
          ) : (
            <div className="field">
              <label htmlFor="meet-f18">Splits — one per line: distance then cumulative time</label>
              <textarea id="meet-f18" className="input" rows={4} value={form.splitsText} onChange={set('splitsText')}
                placeholder={'50 31.36\n100 1:05.20'} style={{ fontFamily: 'var(--font-mono, monospace)', fontSize: 13 }} />
            </div>
          )}
          <div className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>
            FINA points are always recomputed from the time, event and pool — they can't be edited.
          </div>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 4 }}>
            <button className="btn btn-secondary" onClick={onClose}>Cancel</button>
            <button className="btn btn-primary" disabled={saving} onClick={submit}>{saving ? 'Saving…' : 'Save result'}</button>
          </div>
        </div>
      </div>
    </div>
  )
}

/* ─────────────────────────── Results tab ─────────────────────────── */

function ResultsTab({ meetId, events, isNational, isAdmin, hasOpenPodium, hasDoublePodium, hostCode, bFinalNoMedals, heatsCategoryMedals, genderDisplayMode, categoryGenderMap, classificationName, onDataChanged, arabOnly }) {
  // "TC" (toutes catégories) is the Tunisian federation's word for the
  // all-ages ranking; every other country's meet calls it Open.
  const openLabel = hostCode === 'TUN' ? 'TC' : 'Open'
  const navigate = useNavigate()
  const [initParams] = useSearchParams()
  // deep link from Records: ?event=&gender=&result= opens that exact swim
  const initialResult = React.useRef(initParams.get('result'))
  const [genderFilter, setGenderFilter] = useState(initParams.get('gender') || '')
  const [eventKey, setEventKey] = useState(() => {
    const e = initParams.get('event')
    const g = initParams.get('gender')
    return e && g ? `${e}|${g}` : ''
  })
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(false)
  const [loadFailed, setLoadFailed] = useState(false)
  const [selectedCategory, setSelectedCategory] = useState('ALL')
  const [selectedRound, setSelectedRound] = useState(null)
  const [expandedRow, setExpandedRow] = useState(null)
  // deep-linked swim: gold-tinted and scrolled into view on arrival
  const [highlightId, setHighlightId] = useState(null)

  useEffect(() => {
    if (!highlightId) return
    const el = document.querySelector(`[data-result-id="${highlightId}"]`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    const t = setTimeout(() => setHighlightId(null), 4000)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [highlightId, loading])
  const [editMode, setEditMode] = useState(false)
  const [editingRow, setEditingRow] = useState(null)
  const [showAddResult, setShowAddResult] = useState(false)
  const [showAddOpenWater, setShowAddOpenWater] = useState(false)
  // Open-water results are only offered inside Arab / African championships.
  const allowOpenWater = ['Arab', 'African'].includes(classificationName)
  // Keep open-water results on their own tab so they never mix with the
  // pool events. The toggle only shows once the meet actually has OW swims.
  const hasOpenWaterEvents = useMemo(() => events.some((e) => e.stroke === 'Open Water'), [events])
  const [discipline, setDiscipline] = useState('POOL') // 'POOL' | 'OW'

  const filteredEvents = useMemo(
    () => events.filter((e) => {
      if ((discipline === 'OW') !== (e.stroke === 'Open Water')) return false
      // Mixed relays are their own events ("4x100 M Medley Relay Mixed"):
      // they stay listed under Men and Women instead of hiding behind a
      // permanent Mixed tab that most events have no use for.
      return !genderFilter || e.gender === genderFilter || e.gender === 'X'
    }),
    [events, genderFilter, discipline],
  )

  // Age-category meets (youth championships) list at least one event with age
  // categories. For those, the gender toggle reads "Boys / Girls" instead of
  // "Men / Women", and the results view shows only age-category results.
  // Gender display: admin can set 'men_women', 'boys_girls', 'all', or '' (auto-detect)
  const genderDisplay = genderDisplayMode || ''
  // 'all' mode: a toggle switches between Men/Women and Boys/Girls views
  const [ageView, setAgeView] = useState('men') // 'men' | 'boys'
  const isAllMode = genderDisplay === 'all'
  const showingBoys = isAllMode ? ageView === 'boys' : (genderDisplay === 'boys_girls' || (genderDisplay === '' && events.some((e) => e.has_categories)))
  const meetHasAgeCategories = showingBoys

  // no "All" option — default to the first gender that has events (Men first).
  // Scoped to the current discipline so switching to Open Water lands on a
  // gender that actually has OW swims.
  useEffect(() => {
    if (events.length === 0) return
    const inDiscipline = (e) => (discipline === 'OW') === (e.stroke === 'Open Water')
    if (!genderFilter || !events.some((e) => e.gender === genderFilter && inDiscipline(e))) {
      const first = ['M', 'F', 'X'].find((g) => events.some((e) => e.gender === g && inDiscipline(e)))
      if (first) setGenderFilter(first)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events, discipline])

  // keep a valid event selected whenever the gender filter changes the list
  useEffect(() => {
    if (filteredEvents.length === 0) { setEventKey(''); return }
    // wait for the gender to be chosen: picking an event from the unfiltered
    // list first loaded the wrong gender's race for a moment (or for good)
    if (!genderFilter) return
    if (!filteredEvents.some((e) => `${e.event_id}|${e.gender}` === eventKey)) {
      setEventKey(`${filteredEvents[0].event_id}|${filteredEvents[0].gender}`)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filteredEvents])

  const selectedEvent = filteredEvents.find((e) => `${e.event_id}|${e.gender}` === eventKey)
    || events.find((e) => `${e.event_id}|${e.gender}` === eventKey)

  // only the latest request may fill the table: a slower, older answer must
  // never replace the race the visitor is looking at now
  const loadSeq = React.useRef(0)
  const loadResults = () => {
    if (!eventKey) return
    const [eventId, gender] = eventKey.split('|')
    const seq = ++loadSeq.current
    setLoading(true)
    setLoadFailed(false)
    getChampionshipResults(meetId, { event: eventId, gender, all_rounds: true })
      .then((res) => {
        if (seq !== loadSeq.current) return
        const data = list(res.data)
        setRows(data)
        const rounds = [...new Set(data.map((r) => r.round_type || ''))]
        rounds.sort((a, b) => roundIdx(a) - roundIdx(b))
        // deep-linked swim: jump to its round and open its splits
        const target = initialResult.current
          && data.find((r) => String(r.id) === String(initialResult.current))
        if (target) {
          initialResult.current = null
          setSelectedRound(target.round_type || '')
          setSelectedCategory('ALL')
          setExpandedRow(target.id)
          setHighlightId(target.id)
        } else {
          setSelectedRound(rounds[0] ?? '')
          setSelectedCategory('ALL')
          setExpandedRow(null)
        }
        setEditingRow(null)
      })
      .catch(() => { if (seq === loadSeq.current) { setRows([]); setLoadFailed(true) } })
      .finally(() => { if (seq === loadSeq.current) setLoading(false) })
  }

  useEffect(() => { loadResults() }, [meetId, eventKey]) // eslint-disable-line react-hooks/exhaustive-deps

  // "Arab only" is a display filter here (not a fetch filter): the full field
  // is loaded so competition places stay real, and foreign rows are hidden.
  const rowIsArab = (r) => {
    const reg = r.nationality_detail?.region || r.swimmer_detail?.nationality_detail?.region
    return reg === 'ARAB' || reg === 'GCC'
  }

  // categories present in this event, ordered by first appearance in the data
  // (which mirrors the original imported file order via ascending result id)
  const categories = useMemo(() => {
    const seen = new Map()
    rows.forEach((r) => {
      const cat = r.category || ''
      if (!seen.has(cat)) seen.set(cat, r.id ?? Infinity)
    })
    return [...seen.keys()].sort((a, b) => (seen.get(a) ?? Infinity) - (seen.get(b) ?? Infinity))
  }, [rows])
  const hasCategories = categories.filter((c) => c !== '').length > 0 && categories.length > 1

  // "General" view on TC meets: the open classification — every category
  // pooled, ranked by time only (this is what the OPEN medals are based on)
  const isOpenView = selectedCategory === 'OPEN'

  // rounds available for the selected category (open view pools A/B finals,
  // so it has no round picker)
  const rounds = useMemo(() => {
    if (isOpenView) return []
    const catRows = selectedCategory === 'ALL' ? rows : rows.filter((r) => (r.category || '') === selectedCategory)
    const rs = [...new Set(catRows.map((r) => r.round_type || ''))]
    rs.sort((a, b) => roundIdx(a) - roundIdx(b))
    return rs
  }, [rows, selectedCategory, isOpenView])

  useEffect(() => {
    if (rounds.length > 0 && !rounds.includes(selectedRound)) setSelectedRound(rounds[0])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rounds])

  // rows for the selected round + category, grouped by category
  const roundsPresent = new Set(rows.map((r) => r.round_type || ''))
  // National meets run Finale A/B/C — each finale has its own podium, so
  // Final B (Consolation) rows also carry medals (matches backend recompute)
  const _MEDAL_ROUNDS = new Set(['Finals', 'Junior Final', 'Final C', 'Final D'])
  // Explicitly preliminary rounds never decide a podium — a live meet's
  // heats-only event just means the final hasn't been swum/imported yet
  // (mirrors backend medals/utils._PRELIM_ROUNDS).
  const _PRELIM_ROUNDS = new Set(['Heats', 'Prelims', 'Semifinals', 'Semis', 'Swim-off'])
  const onlyPrelims = roundsPresent.size > 0
    && [...roundsPresent].every((r) => _PRELIM_ROUNDS.has(r))
  const showMedals = (heatsCategoryMedals && (selectedRound === 'Heats' || selectedRound === 'Prelims'))
    || (!onlyPrelims && (isOpenView
      ? (roundsPresent.has('Finals') || roundsPresent.size <= 1)
      : (_MEDAL_ROUNDS.has(selectedRound)
        || (isNational && selectedRound === 'Consolation' && !bFinalNoMedals)
        || roundsPresent.size <= 1)))
  // Small categories (e.g. Benjamins) often swim heats only — that heats
  // classement IS their podium, so their rows medal even in the Heats view.
  const finalsCats = useMemo(() => new Set(
    rows.filter((r) => r.round_type === 'Finals' || r.round_type === 'Consolation')
      .map((r) => r.category || '')), [rows])
  // Heats view (All categories): pool every category that has a real final
  // into one time-ranked list — heats are seeded across ages, so category
  // splits printed in the source don't reflect separate races.
  const poolHeats = roundLabel(selectedRound) === 'Heats' && selectedCategory === 'ALL'
  const grouped = useMemo(() => {
    let sel
    if (isOpenView) {
      // Open classification: pool Finale A/B across all categories (mirrors
      // the backend's OPEN medal pass), rank purely by time.
      const hasFinals = rows.some((r) => r.round_type === 'Finals')
      // b_final_no_medals meets: the open/TC podium pools Finale A only
      sel = hasFinals
        ? rows.filter((r) => r.round_type === 'Finals'
            || (r.round_type === 'Consolation' && !bFinalNoMedals))
        : rows
    } else {
      sel = rows.filter((r) => (r.round_type || '') === (selectedRound ?? ''))
      if (selectedCategory !== 'ALL') sel = sel.filter((r) => (r.category || '') === selectedCategory)
      // In 'all' mode, filter to only boys or men categories
      if (isAllMode && categoryGenderMap && selectedCategory === 'ALL') {
        sel = sel.filter((r) => {
          const cat = r.category || ''
          if (!cat) return true // uncategorized results show in both
          const mapped = categoryGenderMap[cat]
          return ageView === 'boys' ? mapped === 'boys' : mapped !== 'boys'
        })
      }
    }
    // HC results sink to the bottom of each category, and DNS/DQ/DNF status
    // rows (stored with time 0) sink below everything — a swimmer who didn't
    // finish must never appear above one who did. Times ascending otherwise.
    const sinkTier = (r) => {
      const t = r.hc_type || ''
      if ((t && t !== 'HC' && t !== 'TLD') || !r.time_centiseconds) return 2 // DNS/DQ/DNF (zero-time safety net)
      return r.is_hc ? 1 : 0
    }
    const sorted = [...sel].sort((a, b) => {
      const d = sinkTier(a) - sinkTier(b)
      if (d) return d
      return (a.time_centiseconds || 0) - (b.time_centiseconds || 0)
    })
    if (isOpenView) return sorted.length ? [['OPEN', sorted]] : []
    // Heats are seeded by time across all ages — French-style meets print a
    // separate "Séries" block per single-year category, but the swimmers all
    // raced together. In the Heats view, pool every category that has a real
    // final into one time-ranked list (no category split). Categories that are
    // heats-only keep their own group, because that classement IS their podium.
    const order = []
    const byCat = new Map()
    sorted.forEach((r) => {
      const rawCat = r.category || ''
      const cat = (poolHeats && finalsCats.has(rawCat)) ? '' : rawCat
      if (!byCat.has(cat)) { byCat.set(cat, []); order.push(cat) }
      byCat.get(cat).push(r)
    })
    // Preserve file order: sort categories by the lowest result id seen for
    // each category (import writes rows sequentially, so id tracks file order)
    const minId = new Map()
    rows.forEach((r) => {
      const cat = r.category || ''
      const cur = minId.get(cat)
      if (cur === undefined || (r.id != null && r.id < cur)) minId.set(cat, r.id ?? Infinity)
    })
    order.sort((a, b) => (minId.get(a) ?? Infinity) - (minId.get(b) ?? Infinity))
    // Age-category meets: list the age groups first, then the uncategorized
    // open/senior (18+) bucket as its own group at the end — so the open
    // category is visible by default, not only when picked from the filter.
    // Guarded so a heats-pooled selection (everything pooled under '') or a
    // selection with no named categories at all never blanks the table.
    if (meetHasAgeCategories && !poolHeats) {
      const named = order.filter((c) => c !== '')
      if (named.length > 0) {
        const groups = named.map((cat) => [cat, byCat.get(cat)])
        if (order.includes('')) groups.push(['', byCat.get('')])
        return groups
      }
    }
    return order.map((cat) => [cat, byCat.get(cat)])
  }, [rows, selectedRound, selectedCategory, isOpenView, bFinalNoMedals, finalsCats, meetHasAgeCategories, poolHeats, isAllMode, ageView, categoryGenderMap])

  useEffect(() => { setExpandedRow(null) }, [eventKey, selectedRound, selectedCategory])
  // full list — every swimmer in the selection, no pagination
  const pageGroups = grouped
  const fullByCat = useMemo(() => new Map(grouped), [grouped])

  const isRelay = selectedEvent?.event_name?.toLowerCase().includes('relay')
    || selectedEvent?.display_name?.toLowerCase().includes('relay')

  const startEditRow = (r) => setEditingRow(r)

  // Duplicate rank: give this swimmer the same rank as the one above,
  // then renumber everyone below with dense ranking (1,1,2,3,4 not 1,1,3,4,5)
  const duplicateRank = async (r, arr) => {
    const ranked = arr.filter((x) => !x.is_hc)
    const idx = ranked.findIndex((x) => x.id === r.id)
    if (idx <= 0) return // can't dup the first row
    const aboveRank = ranked[idx - 1].original_rank || idx // rank of row above
    try {
      // Set this result's rank to match the one above
      await updateResult(r.id, { original_rank: aboveRank })
      // Renumber everyone below: dense ranking from (aboveRank + 1)
      let nextRank = aboveRank + 1
      for (let j = idx + 1; j < ranked.length; j++) {
        await updateResult(ranked[j].id, { original_rank: nextRank })
        nextRank++
      }
      loadResults()
      onDataChanged?.()
    } catch {
      notify('Failed to duplicate rank')
    }
  }

  const removeRow = async (r) => {
    if (!window.confirm(`Delete ${r.swimmer_detail?.name}'s result (${r.formatted_time})? This cannot be undone.`)) return
    try {
      await deleteResult(r.id)
      loadResults()
      onDataChanged?.()
    } catch {
      notify('Failed to delete the result')
    }
  }

  if (events.length === 0) {
    return (
      <div className="pad">
        <Empty label="No events for this meet" hint={isAdmin ? 'Import a results file to fill this meet.' : 'Results will appear here once they are published.'} />
        {isAdmin && (
          <div style={{ textAlign: 'center', marginTop: -24, paddingBottom: 24 }}>
            <Link className="btn btn-primary" to={`/import?championship=${meetId}`}>Import results</Link>
          </div>
        )}
      </div>
    )
  }

  const colCount = 5 + (isNational ? 1 : 0) + (editMode ? 1 : 0)

  // Double podium (Tunisian-style meets with foreign guests): guests medal
  // from their source placements, host-country swimmers from a host-only
  // ranking — a guest gold AND a host gold can coexist in the same event
  // (mirrors medals/utils.recompute_medals on the backend).
  // A sheet sometimes numbers a dead heat 1, 2: equal times share the better
  // place, so both rows show the same medal (mirrors medals/utils).
  const sourceRank = (r, among) => {
    if (!r.original_rank) return 0
    if (!(r.time_centiseconds > 0)) return r.original_rank
    return Math.min(...among.filter((x) => x.original_rank && x.time_centiseconds === r.time_centiseconds).map((x) => x.original_rank), r.original_rank)
  }
  const medalRank = (r, ranked, overall) => {
    if (!hasDoublePodium || !hostCode) return overall
    const isHost = (x) => x.swimmer_detail?.nationality_detail?.code === hostCode
    const hosts = ranked.filter(isHost)
    const guests = ranked.filter((x) => !isHost(x))
    if (hosts.length === 0 || guests.length === 0) return overall
    if (!isHost(r)) {
      if (guests.some((x) => x.original_rank)) return sourceRank(r, guests)
      return guests.findIndex((x) => x.time_centiseconds === r.time_centiseconds) + 1
    }
    return hosts.findIndex((x) => x.time_centiseconds === r.time_centiseconds) + 1
  }

  const renderRow = (r, arr) => {
    // Arab-only view: skip foreign rows but keep `arr` (the full field) intact
    // so the ranks below are computed against everyone — a 4th place stays 4th.
    if (arabOnly && !rowIsArab(r)) return null
    // competition ranking: prefer the source placement (original_rank) so a
    // partially-imported meet (e.g. only one Arab swimmer present) shows his
    // real place, not "1st of the rows we have"; tied times share a rank
    // (1,2,2,4); HC unranked. Open/TC pooled view re-ranks by time, so the
    // per-category source rank doesn't apply there.
    const ranked = arr.filter((x) => !x.is_hc)
    const computedRank = r.is_hc ? 0 : ranked.findIndex((x) => x.time_centiseconds === r.time_centiseconds) + 1
    const rank = !r.is_hc && !isOpenView && !poolHeats && r.original_rank ? sourceRank(r, ranked) : computedRank
    const mRank = r.is_hc ? 0 : medalRank(r, ranked, rank)
    // A heats-only *category* is only a real podium when the event ran a
    // final for other categories; a heats-only *event* awaits its final.
    const heatsOnlyCat = !isOpenView && !onlyPrelims && !!r.category && !finalsCats.has(r.category)
    const medalOnRow = (showMedals || heatsOnlyCat) && !r.is_manual && !r.is_hc && mRank >= 1 && mRank <= 3
      // b_final_no_medals meets: Finale B rows never medal, even in the
      // pooled open/TC view (matches backend recompute_medals)
      && !(bFinalNoMedals && r.round_type === 'Consolation')
    const swimmers = r.relay_swimmers || []
    const splits = withFinishSplit(r.splits || [], r.time_centiseconds)
    const hasSub = (isRelay && swimmers.length > 0) || (!isRelay && (splits.length > 0 || r.reaction_time))
    const isExpanded = expandedRow === r.id
    // a relay-team row with nothing to expand does nothing on click: no pointer
    const rowClickable = !editMode && (hasSub || !r.swimmer_detail?.is_relay_team)
    const rowExpands = !editMode && hasSub
    return (
      <React.Fragment key={r.id}>
        <tr
          data-result-id={r.id}
          className={rowClickable ? 'row-link' : undefined}
          // keyboard: only rows that open splits get a tab stop; the others
          // are already reachable through the swimmer link
          tabIndex={rowExpands ? 0 : undefined}
          aria-expanded={rowExpands ? isExpanded : undefined}
          onKeyDown={(e) => {
            if (!rowExpands || e.target !== e.currentTarget || (e.key !== 'Enter' && e.key !== ' ')) return
            e.preventDefault()
            setExpandedRow(isExpanded ? null : r.id)
          }}
          style={{
            cursor: rowClickable ? 'pointer' : 'default',
            background: highlightId === r.id ? 'color-mix(in srgb, var(--asw-gold) 18%, transparent)' : undefined,
            transition: 'background 0.6s',
          }}
          onClick={() => {
            if (editMode) return
            if (hasSub) setExpandedRow(isExpanded ? null : r.id)
            // Relay-team placeholders are clubs, not swimmers — no profile to open
            else if (!r.swimmer_detail?.is_relay_team) navigate(`/swimmers/${r.swimmer_detail?.id || r.swimmer}`)
          }}
        >
          <td className="asw-num">
            {/* the whole rank cell lives in an 18px box (the medal's width) so
                no content — DQ pill, 3-digit rank, fallback font — can widen
                the column; the medal→flag gap stays identical on every meet
                and every phone */}
            <div className="rank-box">
              {r.is_hc ? (
                // the file's own mark (HC / DNS / DQ / DNF / NC …) shows here
                // too — never a blank rank — and the Time column still carries
                // the reason for a no-time row
                <StatusCode raw={r.hc_type || 'HC'} className="tag tag-neutral" />
              ) : medalOnRow ? (
                <MedalIcon type={mRank === 1 ? 'GOLD' : mRank === 2 ? 'SILVER' : 'BRONZE'} size={18} style={{ display: 'block' }} />
              ) : (
                rank || '—'
              )}
            </div>
          </td>
          <td className="swimmer-cell">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
              <SwimmerLink swimmerId={r.swimmer_detail?.id || r.swimmer} detail={r.swimmer_detail} resultNationality={r.nationality_detail} isNational={isNational} />
              {!isRelay && (r.team || '').toUpperCase() === 'LP' && (
                <span className="tag tag-outline" title="No club — transferring (libre passage)">LP</span>
              )}
              {hasSub && (
                // marginLeft auto pins every SPLITS/TEAM badge to the cell's
                // right edge so they line up in one column across all rows
                <span
                  className="splits-chip"
                  style={{
                    flex: 'none', marginLeft: 'auto',
                    display: 'inline-flex', alignItems: 'center', gap: 4,
                    padding: '2px 4px', cursor: 'pointer',
                    fontSize: 11, fontWeight: 800, letterSpacing: '0.08em',
                    fontFamily: 'var(--font-heading)',
                    border: `1px solid ${isExpanded ? 'var(--color-accent-800)' : 'var(--asw-gold)'}`,
                    background: isExpanded ? 'var(--color-accent-800)' : 'color-mix(in srgb, var(--asw-gold) 14%, transparent)',
                    color: isExpanded ? '#fff' : 'var(--color-accent-800)',
                  }}
                >
                  {isRelay ? 'TEAM' : splits.length > 0 ? 'SPLITS' : 'RT'} {isExpanded ? '▲' : '▼'}
                </span>
              )}
            </div>
          </td>
          <td className="num asw-num hide-mobile">{r.age_at_competition ?? '—'}</td>
          {isNational && (
            <td className="text-muted hide-mobile">
              {/* single line + ellipsis so long club names never stretch
                  row heights (keeps every meet's table looking the same) */}
              <span className="am-team" title={r.team || undefined}>
                {r.team || '—'}
              </span>
            </td>
          )}
          <td className="time asw-time">
            {!r.time_centiseconds
              ? <StatusCode raw={r.hc_type} />
              : isRelay && swimmers.length === 1 && swimmers[0]?.split_time && swimmers[0]?.first_leg !== false
              ? <span title={`Relay time: ${r.formatted_time}`}>{swimmers[0].split_time} <span className="micro" style={{ color: 'var(--color-accent)', fontWeight: 700, fontSize: 11 }}>SPLIT</span></span>
              : r.formatted_time}
          </td>
          <td className="num asw-num">{r.fina_points ?? '—'}</td>
          {editMode && (
            <td className="num" style={{ whiteSpace: 'nowrap' }}>
              <span style={{ display: 'inline-flex', gap: 6 }}>
                <button className="btn btn-ghost" style={{ padding: '4px 8px', fontSize: 12 }} title="Give same rank as swimmer above (shift below)" onClick={(e) => { e.stopPropagation(); duplicateRank(r, arr) }}>Dup ↑</button>
                <button className="btn btn-ghost" style={{ padding: '4px 8px', fontSize: 12 }} onClick={(e) => { e.stopPropagation(); startEditRow(r) }}>Edit</button>
                <button className="btn btn-ghost" style={{ padding: '4px 8px', fontSize: 12, color: 'var(--asw-slow)' }} onClick={(e) => { e.stopPropagation(); removeRow(r) }}>Delete</button>
              </span>
            </td>
          )}
        </tr>
        {isExpanded && !isRelay && (splits.length > 0 || r.reaction_time) && (
          <tr style={{ background: 'var(--color-surface)' }}>
            <td colSpan={colCount} style={{ padding: '10px 12px' }}>
              {/* one continuous strip — fills the whole row (a lone floating
                  box looks broken) and scrolls sideways for long events */}
              {splits.length === 0 ? (
                // reaction time alone: a full-width band, label and value on
                // one line, never a tiny orphan box in an empty row
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, padding: '6px 12px', border: '1px solid var(--color-divider)', background: 'var(--color-accent-100)' }}>
                  <span className="micro" style={{ fontSize: 11, letterSpacing: '0.08em', color: 'var(--color-accent-800)' }}>REACTION TIME</span>
                  <span className="asw-num" style={{ fontSize: 14, fontWeight: 800, color: 'var(--color-accent-800)' }}>{Number(r.reaction_time).toFixed(2)}</span>
                </div>
              ) : (
                <div style={{ overflowX: 'auto' }}>
                  <div style={{ display: 'flex', alignItems: 'stretch', minWidth: '100%', border: '1px solid var(--color-divider)', background: 'var(--color-bg)' }}>
                    {r.reaction_time && (
                      <div style={{ flex: '1 0 auto', padding: '4px 12px', textAlign: 'center', whiteSpace: 'nowrap', borderRight: '1px solid var(--color-divider)', background: 'var(--color-accent-100)' }}>
                        <div className="micro" style={{ fontSize: 11, marginBottom: 2, color: 'var(--color-accent-800)' }}>RT</div>
                        <div className="asw-num" style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-accent-800)' }}>{Number(r.reaction_time).toFixed(2)}</div>
                      </div>
                    )}
                    {splits.map((s, j) => (
                      <div key={j} style={{ flex: '1 0 auto', padding: '4px 12px', textAlign: 'center', whiteSpace: 'nowrap', borderRight: j < splits.length - 1 ? '1px solid var(--color-divider)' : 'none' }}>
                        <div className="micro" style={{ fontSize: 11, marginBottom: 2 }}>{s.distance ? `${s.distance}m` : `#${j + 1}`}</div>
                        <div className="asw-num" style={{ fontSize: 13, fontWeight: 700 }}>{s.time}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </td>
          </tr>
        )}
        {isExpanded && isRelay && (r.relay_swimmers_detail || swimmers).map((s, j) => {
          const name = typeof s === 'string' ? s : s?.name
          const swId = s?.swimmer_id
          const splitTime = typeof s === 'object' ? (s?.split_time || '—') : '—'
          return (
            <tr key={`${r.id}-${j}`} style={{ background: 'var(--color-surface)', cursor: swId ? 'pointer' : 'default' }}
              onClick={() => { if (swId) navigate(`/swimmers/${swId}`) }}>
              <td className="asw-num text-muted num" style={{ fontSize: 12 }}>{j + 1}</td>
              <td style={{ paddingLeft: 36, fontSize: 13 }}>
                {swId ? (
                  <Link to={`/swimmers/${swId}`} style={{ color: 'inherit', textDecoration: 'none', fontWeight: 600 }}
                    onClick={(e) => e.stopPropagation()}>{name}</Link>
                ) : name}
              </td>
              <td className="hide-mobile" />
              {isNational && <td className="hide-mobile" />}
              <td className="time asw-num text-muted">{splitTime}</td>
              <td colSpan={editMode ? 2 : 1} />
            </tr>
          )
        })}
      </React.Fragment>
    )
  }

  return (
    <div className="pad am-results">
      {/* Pool / Open Water discipline switch — only when the meet has OW swims */}
      {hasOpenWaterEvents && (
        <div style={{ marginBottom: 16 }}>
          <Seg
            options={[{ value: 'POOL', label: 'Pool' }, { value: 'OW', label: 'Open Water' }]}
            value={discipline}
            onChange={setDiscipline}
          />
        </div>
      )}

      {/* results bar — the event is what people change most, so it leads as a
          title with previous / next beside it (Fitts). Everything that narrows
          that event sits on one line under it, in one shaded band (Common
          Region), each choice visible and one tap away instead of inside a
          menu (Hick's Law). */}
      <div className="am-resbar">
        {(() => {
          const idx = filteredEvents.findIndex((e) => `${e.event_id}|${e.gender}` === eventKey)
          const name = (ev) => (ev.display_name || ev.event_name || '').replace(/\s*[—–-]\s*(Men|Women|Mixed)\s*$/i, '')
          const prev = idx > 0 ? filteredEvents[idx - 1] : null
          const next = idx >= 0 ? filteredEvents[idx + 1] : null
          const step = (ev) => ev && setEventKey(`${ev.event_id}|${ev.gender}`)
          return (
            <div className="am-resbar-event">
              <button type="button" className="am-resbar-step" disabled={!prev} onClick={() => step(prev)}
                aria-label={prev ? `Previous event: ${name(prev)}` : 'No previous event'}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
              </button>
              <div className="am-resbar-pick">
                <label className="sr-only" htmlFor="meet-f19">{discipline === 'OW' ? 'Open water event' : 'Event'}</label>
                <select id="meet-f19" className="am-resbar-select" value={eventKey} onChange={(e) => setEventKey(e.target.value)}>
            {/* Chunking: a long event list is grouped by stroke */}
            {(() => {
              const opt = (ev) => (
                <option key={`${ev.event_id}|${ev.gender}`} value={`${ev.event_id}|${ev.gender}`}>
                  {(ev.display_name || ev.event_name || '').replace(/\s*[—–-]\s*(Men|Women|Mixed)\s*$/i, '')}
                </option>
              )
              const strokes = [...new Set(filteredEvents.map((ev) => ev.stroke || 'Other'))]
              if (filteredEvents.length <= 9 || strokes.length < 2) return filteredEvents.map(opt)
              return strokes.map((st) => (
                <optgroup key={st} label={st}>
                  {filteredEvents.filter((ev) => (ev.stroke || 'Other') === st).map(opt)}
                </optgroup>
              ))
            })()}
                </select>
              </div>
              <button type="button" className="am-resbar-step" disabled={!next} onClick={() => step(next)}
                aria-label={next ? `Next event: ${name(next)}` : 'No next event'}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg>
              </button>
            </div>
          )
        })()}
        <div className="am-resbar-opts">
        {(() => {
          // Mixed relays live in the event list itself, so the Mixed tab only
          // materialises while a mixed event is open (it is a state marker
          // there, not a filter most events can use).
          const onMixedEvent = selectedEvent?.gender === 'X' || genderFilter === 'X'
          const genderOptions = (() => {
            const has = (g) => events.some((e) => e.gender === g && (discipline === 'OW') === (e.stroke === 'Open Water'))
            if (isAllMode) {
              const opts = []
              if (has('M')) opts.push({ value: 'M_MEN', label: 'Men' })
              if (has('F')) opts.push({ value: 'F_WOMEN', label: 'Women' })
              if (has('M')) opts.push({ value: 'M_BOYS', label: 'Boys' })
              if (has('F')) opts.push({ value: 'F_GIRLS', label: 'Girls' })
              if (has('X') && onMixedEvent) opts.push({ value: 'X', label: 'Mixed' })
              return opts
            }
            return [
              { value: 'M', label: showingBoys ? 'Boys' : 'Men' },
              { value: 'F', label: showingBoys ? 'Girls' : 'Women' },
              ...(onMixedEvent ? [{ value: 'X', label: 'Mixed' }] : []),
            ].filter((o) => has(o.value))
          })()
          if (genderOptions.length < 2) return null
          return (
        <div className="am-resbar-seg" role="group" aria-label="Gender">
        <Seg
          options={genderOptions}
          value={onMixedEvent && selectedEvent?.gender === 'X' ? 'X'
            : isAllMode ? `${genderFilter}_${ageView === 'boys' ? (genderFilter === 'M' ? 'BOYS' : 'GIRLS') : (genderFilter === 'M' ? 'MEN' : genderFilter === 'F' ? 'WOMEN' : '')}` : genderFilter}
          onChange={(v) => {
            // leaving a mixed event via Men/Women: the mixed event is still in
            // the target list, so land on that gender's first event explicitly
            const jump = (g) => {
              if (selectedEvent?.gender !== 'X') return
              const tgt = events.find((e) => e.gender === g && (discipline === 'OW') === (e.stroke === 'Open Water'))
              if (tgt) setEventKey(`${tgt.event_id}|${tgt.gender}`)
            }
            if (v === 'M_MEN') { setGenderFilter('M'); setAgeView('men'); jump('M') }
            else if (v === 'F_WOMEN') { setGenderFilter('F'); setAgeView('men'); jump('F') }
            else if (v === 'M_BOYS') { setGenderFilter('M'); setAgeView('boys'); jump('M') }
            else if (v === 'F_GIRLS') { setGenderFilter('F'); setAgeView('boys'); jump('F') }
            else { setGenderFilter(v); setAgeView('men'); if (v !== 'X') jump(v) }
          }}
        />
        </div>
          )
        })()}
        {rounds.length > 1 && (
          <div className="am-resbar-seg" role="group" aria-label="Round">
            <Seg
              options={rounds.map((r) => ({ value: r, label: roundLabel(r, rounds) }))}
              value={selectedRound}
              onChange={(r) => { setSelectedRound(r); setExpandedRow(null) }}
            />
          </div>
        )}
        {hasCategories && (() => {
          const cats = [{ value: 'ALL', label: 'All ages' }]
          if (hasOpenPodium) cats.push({ value: 'OPEN', label: openLabel })
          categories.forEach((c) => {
            if (!c) return
            if (isAllMode && categoryGenderMap) {
              const mapped = categoryGenderMap[c]
              if (ageView === 'boys' ? mapped !== 'boys' : mapped === 'boys') return
            }
            cats.push({ value: c, label: displayCategory(c) })
          })
          // The uncategorized (blank) group in a meet that otherwise has age
          // groups is the open / senior category — offered so it isn't hidden.
          if (categories.includes('')) cats.push({ value: '', label: 'Open' })
          // youngest first; a group with no age in its name keeps its place after them
          const ageOf = (v) => { const n = String(v).match(/\d+/); return n ? Number(n[0]) + (/over|\+|above/i.test(v) ? 0.5 : 0) : 999 }
          const head = cats.filter((c) => c.value === 'ALL' || c.value === 'OPEN')
          const rest = cats.filter((c) => c.value !== 'ALL' && c.value !== 'OPEN').sort((a, b) => ageOf(a.value) - ageOf(b.value))
          cats.splice(0, cats.length, ...head, ...rest)
          return (
            <div className="am-resbar-cats" role="group" aria-label="Age category">
              {cats.map((c) => (
                <button key={c.value || 'open'} type="button"
                  className={`am-resbar-chip${selectedCategory === c.value ? ' on' : ''}`}
                  aria-pressed={selectedCategory === c.value}
                  onClick={() => { setSelectedCategory(c.value); setExpandedRow(null) }}>
                  {c.label}
                </button>
              ))}
            </div>
          )
        })()}
        {isAdmin && (
          <div className="am-resbar-admin">
            <button
              className={`btn ${editMode ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => { setEditMode((m) => !m); setEditingRow(null) }}
            >
              {editMode ? 'Done editing' : 'Edit results'}
            </button>
            <button className="btn btn-secondary" onClick={() => setShowAddResult(true)}>Add result</button>
            {allowOpenWater && (
              <button className="btn btn-secondary" onClick={() => setShowAddOpenWater(true)}>Add OW result</button>
            )}
          </div>
        )}
        </div>
      </div>

      {isAdmin && showAddResult && (
        <AddResultModal
          meetId={meetId}
          defaultEventId={selectedEvent?.event_id}
          onClose={() => setShowAddResult(false)}
          onAdded={() => { setShowAddResult(false); loadResults(); if (onDataChanged) onDataChanged() }}
        />
      )}

      {isAdmin && showAddOpenWater && (
        <AddResultModal
          meetId={meetId}
          openWaterMode
          onClose={() => setShowAddOpenWater(false)}
          onAdded={() => { setShowAddOpenWater(false); loadResults(); if (onDataChanged) onDataChanged() }}
        />
      )}

      {isAdmin && editingRow && (
        <EditResultModal
          result={editingRow}
          isRelay={isRelay}
          onClose={() => setEditingRow(null)}
          onSaved={() => { setEditingRow(null); loadResults(); if (onDataChanged) onDataChanged() }}
        />
      )}

      {loading && <Loading label="Loading results" />}
      {/* Paradox of the Active User: a failed load says so and offers a retry */}
      {!loading && grouped.length === 0 && (loadFailed ? (
        <Empty label="Results could not be loaded" hint="Check your connection and try again.">
          <button type="button" className="btn btn-secondary" onClick={loadResults}>Try again</button>
        </Empty>
      ) : (
        <Empty label="No results for this selection" hint="Try another event, category or round." />
      ))}

      {!loading && grouped.length > 0 && (
        <div className="table-scroll">
          <table className="table results-table">
            <thead>
              <tr>
                <th className="rank-col"><span className="hide-mobile">Rank</span><span className="show-mobile">R</span></th>
                <th>Swimmer</th>
                <th className="num hide-mobile">Age</th>
                {isNational && <th className="hide-mobile">Team</th>}
                <th className="time">Time</th>
                <th className="num">FINA</th>
                {editMode && <th className="num">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {pageGroups.map(([cat, catRows], gi) => (
                <React.Fragment key={`${cat || '_general'}-${gi}`}>
                  {isOpenView && gi === 0 && (
                    <tr className="am-res-group">
                      <td colSpan={colCount} className="kicker">{openLabel} — all categories, ranked by time</td>
                    </tr>
                  )}
                  {selectedCategory === 'ALL' && hasCategories && (
                    <tr className="am-res-group">
                      <td colSpan={colCount} className="kicker">{displayCategory(cat) || 'Open'}</td>
                    </tr>
                  )}
                  {catRows.map((r) => renderRow(r, fullByCat.get(cat) || catRows))}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Flow + Peak-End: the table ends with the next event, so browsing a
          meet does not mean scrolling back up to the menu each time */}
      {(() => {
        const idx = filteredEvents.findIndex((e) => `${e.event_id}|${e.gender}` === eventKey)
        if (loading || idx < 0 || filteredEvents.length < 2) return null
        const name = (ev) => (ev.display_name || ev.event_name || '').replace(/\s*[—–-]\s*(Men|Women|Mixed)\s*$/i, '')
        const go = (ev) => { setEventKey(`${ev.event_id}|${ev.gender}`); window.scrollTo({ top: 0 }) }
        const prev = filteredEvents[idx - 1]
        const next = filteredEvents[idx + 1]
        return (
          <div className="meets-eventnav">
            {prev ? <button type="button" className="btn btn-ghost" onClick={() => go(prev)}>← {name(prev)}</button> : <span />}
            <span className="micro asw-num">Event {idx + 1} of {filteredEvents.length}</span>
            {next ? <button type="button" className="btn btn-secondary" onClick={() => go(next)}>{name(next)} →</button> : <span />}
          </div>
        )
      })()}
    </div>
  )
}

/* ──────────────────────── Featured #1 cards ─────────────────────── */

// Special card with photo for the top male and top female athlete of a
// tab (PBs, Top performances, Most improved, Most decorated).
function FeaturedCards({ picks, sideBySide = false, stackOnPhone = false, hideRank = false }) {
  const navigate = useNavigate()
  const shown = picks.filter(Boolean)
  if (shown.length === 0) return null
  return (
    <div className={stackOnPhone ? 'featured-stack-phone' : undefined} style={{
      display: 'grid',
      // sideBySide keeps the two cards on one row even on phone widths;
      // a single pick never reserves an empty second column and caps narrower
      gridTemplateColumns: sideBySide && shown.length > 1 ? 'repeat(2, minmax(0, 1fr))' : 'repeat(auto-fit, minmax(250px, 1fr))',
      gap: 12, marginBottom: 22, maxWidth: shown.length === 1 ? 420 : undefined,
    }}>
      {shown.map((p) => (
        <div
          key={p.tag}
          className={p.swimmer_id ? 'row-link' : undefined}
          {...rowLink(p.swimmer_id ? () => navigate(`/swimmers/${p.swimmer_id}`) : null)}
          style={{
            border: '1px solid var(--color-divider)', background: sideBySide ? '#fff' : 'var(--color-surface)',
            borderTop: '3px solid var(--color-box-top)', display: 'flex', gap: 12,
            cursor: p.swimmer_id ? 'pointer' : 'default', overflow: 'hidden',
          }}
        >
          <div className="grayscale" style={{ width: sideBySide ? 'clamp(64px, 20vw, 84px)' : 84, aspectRatio: '4 / 5' /* the portrait's own shape: shown whole, never cropped sideways */, alignSelf: 'center', flex: 'none', background: 'var(--color-accent-800)', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 28, overflow: 'hidden' }}>
            {p.photo
              ? <Pic kind="person" w={160} src={p.photo} />
              : nameInitials(p.name)}
          </div>
          <div style={{ flex: 1, minWidth: 0, padding: '10px 12px 10px 0', display: 'flex', flexDirection: 'column', gap: 4, justifyContent: 'center' }}>
            <div className="micro" style={{ color: 'var(--color-accent-800)', fontWeight: 700 }}>{hideRank ? p.tag : `#1 · ${p.tag}`}</div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
              <Flag code={p.nationality_code} name={p.name} />
              <span style={{ fontWeight: 800, fontSize: 14, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{p.name}</span>
            </div>
            {p.sub && <div className="micro" style={{ fontSize: 11, textTransform: 'none', letterSpacing: 0 }}>{p.sub}</div>}
            {p.value && (
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 6 }}>
                <span className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 20, lineHeight: 1 }}>{p.value}</span>
                {p.valueLabel && <span className="micro" style={{ fontSize: 11 }}>{p.valueLabel}</span>}
              </div>
            )}
            {/* medal tally as icons (not G/S/B letters) */}
            {p.medals && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                {[['GOLD', p.medals.gold], ['SILVER', p.medals.silver], ['BRONZE', p.medals.bronze]].map(([t, n]) => (
                  <span key={t} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <MedalIcon type={t} size={15} />
                    <span className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 16, lineHeight: 1 }}>{n}</span>
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      ))}
    </div>
  )
}

/* ─────────────────────────── Medals tab ─────────────────────────── */

/* Dropdown body for a club/country tally row: every athlete's medals
   from that entity at this meet. */
function EntityAthleteMedals({ medals, isNational }) {
  const navigate = useNavigate()
  const order = { GOLD: 0, SILVER: 1, BRONZE: 2 }
  const groups = []
  const byId = new Map()
  medals.forEach((m) => {
    const sid = m.swimmer_detail?.id || m.swimmer
    let g = byId.get(sid)
    if (!g) { g = { swimmer: m.swimmer_detail, medals: [] }; byId.set(sid, g); groups.push(g) }
    g.medals.push(m)
  })
  groups.forEach((g) => {
    g.gold = g.medals.filter((m) => m.medal_type === 'GOLD').length
    g.silver = g.medals.filter((m) => m.medal_type === 'SILVER').length
    g.bronze = g.medals.filter((m) => m.medal_type === 'BRONZE').length
    g.medals.sort((a, b) => (order[a.medal_type] ?? 3) - (order[b.medal_type] ?? 3))
  })
  groups.sort((a, b) => b.gold - a.gold || b.silver - a.silver || b.bronze - a.bronze || nameTie(a, b))
  if (groups.length === 0) {
    return <div className="micro" style={{ padding: '16px 16px' }}>No athlete medals recorded</div>
  }
  // a relay medal belongs to the team, not to a person named after the country
  const teamName = isNational ? 'Relay team' : 'National team'
  const people = groups.filter((g) => !g.swimmer?.is_relay_team).length
  const num = (n, extra = '') => <span className={`md-n asw-num${n ? '' : ' md-n-0'}${extra}`}>{n || '–'}</span>
  return (
    <div className="md-panel">
      <div className="md-head">
        <span>Medallists</span>
        <span className="asw-num">{people} swimmer{people === 1 ? '' : 's'}{groups.length > people ? ' · relays' : ''}</span>
      </div>
      {groups.map((g, gi) => {
        const sw = g.swimmer
        const isRelay = sw?.is_relay_team
        return (
          <div key={sw?.id || gi} className="md-row">
            <div className="md-who">
              {isRelay ? (
                <span className="md-name md-name-static">
                  <span>{teamName}</span>
                  <span className="tag tag-accent" style={{ flex: 'none', fontSize: 11 }}>Relay</span>
                </span>
              ) : (
                <button type="button" className="md-name" onClick={() => navigate(`/swimmers/${sw?.id}`)}>
                  <span>{sw?.name}</span>
                </button>
              )}
              <div className="md-events">
                {g.medals.map((m, mi) => (
                  <span key={m.id || mi} className={`md-ev md-ev-${m.medal_type}`} title={m.medal_type.charAt(0) + m.medal_type.slice(1).toLowerCase()}>
                    <i aria-hidden="true" />
                    <span className="sr-only">{m.medal_type.toLowerCase()}: </span>
                    {m.event_detail?.name}{m.scope === 'OPEN' ? ' · Open' : ''}
                  </span>
                ))}
              </div>
            </div>
            {num(g.gold)}{num(g.silver)}{num(g.bronze)}{num(g.gold + g.silver + g.bronze, ' md-n-total')}
          </div>
        )
      })}
    </div>
  )
}

/* Dropdown body for a swimmer tally row: every medal that swimmer won at
   this meet, one aligned line per medal, plus a link to the full profile
   (the row click now toggles this panel instead of navigating). */
function SwimmerMedalDetails({ medals, swimmerId }) {
  const order = { GOLD: 0, SILVER: 1, BRONZE: 2 }
  const sorted = [...medals].sort((a, b) => (order[a.medal_type] ?? 3) - (order[b.medal_type] ?? 3))
  if (sorted.length === 0) {
    return <div className="micro" style={{ padding: '16px 16px' }}>No medals recorded</div>
  }
  return (
    <div className="medal-drop">
      {sorted.map((m, i) => (
        <div key={m.id || i} className="medal-drop-medal">
          <span className="medal-drop-medal-type">
            <MedalIcon type={m.medal_type} size={14} />
            {m.medal_type === 'GOLD' ? 'Gold' : m.medal_type === 'SILVER' ? 'Silver' : 'Bronze'}
          </span>
          <span style={{ fontWeight: 700, fontSize: 13, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {m.event_detail?.name}
          </span>
          {m.scope === 'OPEN' && <span className="tag tag-neutral" style={{ flex: 'none' }}>Open podium</span>}
        </div>
      ))}
      {swimmerId && (
        <Link to={`/swimmers/${swimmerId}`} className="medal-drop-profile" onClick={(e) => e.stopPropagation()}>
          Full profile →
        </Link>
      )}
    </div>
  )
}

function MedalsTab({ meetId, isNational, arabOnly }) {
  const ar = arabOnly ? { arab: 1 } : {}
  const navigate = useNavigate()
  const [loaded, setLoaded] = useState(false)
  const [medals, setMedals] = useState([])
  const [country, setCountry] = useState([])
  const [club, setClub] = useState([])
  const [swimmer, setSwimmer] = useState([])
  const [scope, setScope] = useState(isNational ? 'club' : 'country')
  const [swimmerGender, setSwimmerGender] = useState('ALL')
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    let alive = true
    Promise.allSettled([
      getMedals({ championship: meetId, page_size: 500, ...ar }),
      getMedalSummary({ championship: meetId, ...ar }),
      getMedalClubSummary({ championship: meetId, ...ar }),
      getMedalSwimmerSummary({ championship: meetId, limit: 'all', ...ar }),
    ]).then(([m, c, cl, s]) => {
      if (!alive) return
      setFailed([m, c, cl, s].every((r) => r.status !== 'fulfilled'))
      setMedals(list(val(m)))
      setCountry(list(val(c)))
      setClub(list(val(cl)))
      setSwimmer(list(val(s)))
      setLoaded(true)
    })
    return () => { alive = false }
  }, [meetId, retry, arabOnly]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!loaded) return <Loading label="Loading medals" />
  if (failed) return <LoadFailed what="The medals" onRetry={() => { setLoaded(false); setRetry((n) => n + 1) }} />

  const goldCount = medals.filter((m) => m.medal_type === 'GOLD').length
  const silverCount = medals.filter((m) => m.medal_type === 'SILVER').length
  const bronzeCount = medals.filter((m) => m.medal_type === 'BRONZE').length

  if (medals.length === 0 && country.length === 0 && club.length === 0 && swimmer.length === 0) {
    return <Empty label="No medals yet" hint="Medals are worked out from the final results, so they appear once finals are in." />
  }

  // International meets NEVER show a club tally — only country + swimmer.
  const scopeOptions = [
    !isNational && country.length > 0 && { value: 'country', label: 'Country Tally' },
    isNational && club.length > 0 && { value: 'club', label: 'Club Tally' },
    swimmer.length > 0 && { value: 'swimmer', label: 'Swimmer Tally' },
  ].filter(Boolean)

  // Keep the selected scope valid for this meet type
  const activeScope = scopeOptions.some((o) => o.value === scope)
    ? scope : (scopeOptions[0]?.value || 'swimmer')

  let tallyRows = activeScope === 'country' ? country : activeScope === 'club' ? club : swimmer
  if (activeScope === 'swimmer' && swimmerGender !== 'ALL') {
    tallyRows = tallyRows.filter((r) => r.swimmer__sex === swimmerGender)
  }

  // Most decorated: top male + female athletes by medal tally
  const decoratedPick = (sex, tag) => {
    const r = swimmer.find((x) => x.swimmer__sex === sex)
    if (!r) return null
    return {
      tag,
      swimmer_id: r.swimmer__id,
      name: r.swimmer__name,
      nationality_code: r.swimmer__nationality__code,
      photo: r.swimmer__photo,
      sub: 'Most decorated',
      medals: { gold: r.gold || 0, silver: r.silver || 0, bronze: r.bronze || 0 },
    }
  }

  return (
    <div>
      {/* medal counts strip */}
      {medals.length > 0 && (
        <div className="counts rule-b" style={{ gridTemplateColumns: 'repeat(3, 1fr)' }}>
          {[
            ['GOLD', goldCount, 'Gold', 'var(--asw-gold)'],
            ['SILVER', silverCount, 'Silver', 'var(--asw-silver)'],
            ['BRONZE', bronzeCount, 'Bronze', 'var(--asw-bronze)'],
          ].map(([type, n, label, color]) => (
            <div key={type}>
              <div className="n" style={{ color, display: 'flex', alignItems: 'center', gap: 12 }}>
                <MedalIcon type={type} size={24} />{n}
              </div>
              <div className="l">{label}</div>
            </div>
          ))}
        </div>
      )}

      <div className="pad">
        {/* desktop: men + women side by side; phone: stacked so full names show */}
        <FeaturedCards sideBySide stackOnPhone hideRank picks={[decoratedPick('M', 'Men'), decoratedPick('F', 'Women')]} />
        {/* tally */}
        {scopeOptions.length > 0 && (
          <>
            <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', marginBottom: 16 }}>
              <Seg options={scopeOptions} value={activeScope} onChange={setScope} />
              {activeScope === 'swimmer' && (
                <Seg
                  options={[{ value: 'ALL', label: 'All' }, { value: 'M', label: 'Men' }, { value: 'F', label: 'Women' }]}
                  value={swimmerGender}
                  onChange={setSwimmerGender}
                />
              )}
            </div>
            {tallyRows.length === 0 ? (
              <Empty label="No medals recorded" hint="Try another filter above." />
            ) : (
              <div style={{ marginBottom: 28 }}>
                <MedalStandings
                  rows={tallyRows}
                  entityHeader={activeScope === 'country' ? 'Country' : activeScope === 'club' ? 'Club' : 'Swimmer'}
                  // country / club cards: no 1st-2nd-3rd label (the order says it);
                  // swimmer cards: long names need the full width, so they stack on phone
                  stackPodiumOnPhone
                  rowKey={(row, i) => row.swimmer__id || row.team_key || row.swimmer__nationality__code || i}
                  // Every tally row drops down the medal detail: club/nation
                  // rows list each athlete's medals, swimmer rows list that
                  // swimmer's own medals one per line.
                  expandContent={activeScope === 'swimmer'
                    ? (row) => (
                      <SwimmerMedalDetails
                        swimmerId={row.swimmer__id}
                        medals={medals.filter((m) => (m.swimmer_detail?.id || m.swimmer) === row.swimmer__id)}
                      />
                    )
                    : (row) => (
                      <EntityAthleteMedals
                        isNational={isNational}
                        medals={activeScope === 'club'
                          ? medals.filter((m) => m.team_key && m.team_key === row.team_key)
                          : medals.filter((m) => m.nationality_code && m.nationality_code === row.swimmer__nationality__code)}
                      />
                    )}
                  renderPodiumChip={(row) => (
                    activeScope === 'club' ? (
                      <>
                        <ClubLogo logo={row.team_logo} name={row.result__team} size={20} />
                        <span style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 13, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{row.result__team || '—'}</span>
                      </>
                    ) : (
                      <>
                        <Flag code={row.swimmer__nationality__code} name={row.swimmer__nationality__name} />
                        <span style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 14, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {activeScope === 'swimmer' ? row.swimmer__name : (row.swimmer__nationality__name || row.swimmer__nationality__code)}
                        </span>
                      </>
                    )
                  )}
                  renderEntity={(row) => (
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 12, minWidth: 0 }}>
                      {activeScope === 'country' && (
                        <>
                          <Flag code={row.swimmer__nationality__code} name={row.swimmer__nationality__name} />
                          <span style={{ fontWeight: 700, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{row.swimmer__nationality__name}</span>
                        </>
                      )}
                      {activeScope === 'club' && (
                        <>
                          <ClubLogo logo={row.team_logo} name={row.result__team} />
                          <span style={{ fontWeight: 700, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {row.result__team || '—'}
                          </span>
                        </>
                      )}
                      {activeScope === 'swimmer' && (
                        <>
                          <Flag code={row.swimmer__nationality__code} name={row.swimmer__nationality__name} />
                          <span style={{ fontWeight: 700, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{row.swimmer__name}</span>
                        </>
                      )}
                    </span>
                  )}
                />
              </div>
            )}
          </>
        )}

      </div>
    </div>
  )
}

/* ────────────────────────── Statistics tab ────────────────────────── */

function PersonalBestsTab({ stats, onRetry }) {
  const navigate = useNavigate()
  const [pbGender, setPbGender] = useState('ALL')
  if (!stats) return <LoadFailed what="Personal bests" onRetry={onRetry} />

  // Only swims that actually improved a previous best — first-ever swims
  // in an event are not "personal bests achieved".
  const pbs = (stats?.personal_bests || []).filter((s) => s.previous_best)
  const hasPbs = pbs.length > 0
  if (!hasPbs) return <Empty label="No personal bests yet" hint="Swims that beat a swimmer's previous best time are listed here." />

  // #1 male and female by FINA points (list is FINA-sorted)
  const pbPick = (sex, tag) => {
    const s = pbs.find((x) => x.gender === sex)
    if (!s) return null
    return {
      tag,
      swimmer_id: s.swimmer_id,
      name: s.swimmer_name,
      nationality_code: s.nationality_code,
      photo: s.photo,
      sub: s.event_name,
      value: s.time,
      valueLabel: s.fina_points ? formatPoints(s.fina_points) : '',
    }
  }

  const both = pbs.some((x) => x.gender === 'M') && pbs.some((x) => x.gender === 'F')
  const shown = pbs.filter((x) => pbGender === 'ALL' || x.gender === pbGender)
  return (
    <div className="pad am-list">
      <FeaturedCards picks={[pbPick('M', 'Men'), pbPick('F', 'Women')]} />
      <div className="am-list-head">
        <div>
          <div className="kicker">Personal bests achieved</div>
          <div className="am-list-note">Swims that beat the swimmer's own all-time best · {shown.length} listed, best points first</div>
        </div>
        {both && (
          <Seg options={[{ value: 'ALL', label: 'Overall' }, { value: 'M', label: 'Men' }, { value: 'F', label: 'Women' }]} value={pbGender} onChange={setPbGender} />
        )}
      </div>
      {/* one row per swim on one column grid: who and what on the left, then
          the old time, the new time and the gain reading left to right */}
      <div className="pb-table" role="table" aria-label="Personal bests">
        <div className="pb-row pb-headrow" role="row">
          <span role="columnheader">#</span>
          <span role="columnheader">Swimmer</span>
          <span role="columnheader" className="pb-ev">Event</span>
          <span role="columnheader" className="pb-r">Previous</span>
          <span role="columnheader" className="pb-r">New best</span>
          <span role="columnheader" className="pb-r">Gain</span>
          <span role="columnheader" className="pb-r pb-pts">Points</span>
        </div>
        {shown.map((s, i) => (
          <div key={`${s.swimmer_id}-${s.event_name}-${i}`} className="pb-row row-link" role="row" {...rowLink(() => navigate(`/swimmers/${s.swimmer_id}`))}>
            <span className="pb-rank asw-num" role="cell">{i + 1}</span>
            <span className="pb-who" role="cell">
              <Flag code={s.nationality_code} name={s.nationality} />
              <span className="pb-name">{s.swimmer_name}</span>
              <span className="pb-ev-m">{s.event_name}</span>
            </span>
            <span className="pb-ev" role="cell">{s.event_name}</span>
            <span className="pb-r pb-prev asw-time" role="cell">{s.previous_best}</span>
            <span className="pb-r pb-new asw-time" role="cell">{s.time}</span>
            <span className="pb-r" role="cell">
              {s.improvement_cs > 0 && <span className="pb-gain asw-num">−{(s.improvement_cs / 100).toFixed(2)} s</span>}
            </span>
            <span className="pb-r pb-pts asw-num" role="cell">{s.fina_points != null ? formatPoints(s.fina_points) : '—'}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

/* ──────────────────────── Top performances tab ─────────────────────── */

function TopPerformancesTab({ stats, onRetry }) {
  const navigate = useNavigate()
  const [perfGender, setPerfGender] = useState('overall')
  const [perfScope, setPerfScope] = useState('all')

  const raw = stats?.top_performers || []
  if (!stats) return <LoadFailed what="Top performances" onRetry={onRetry} />
  if (raw.length === 0) return <Empty label="No top performances yet" hint="The highest FINA-point swims appear here once results are in." />

  // Arab-only scope narrows everything below it, featured cards included
  const all = perfScope === 'arab' ? raw.filter((t) => t.is_arab) : raw
  const mixedRegions = raw.some((t) => t.is_arab) && raw.some((t) => !t.is_arab)

  const performers = all
    .filter((t) => perfGender === 'overall' || t.gender === perfGender)
    .slice(0, 30)
  const maxFina = performers[0]?.fina_points || 1

  // #1 male and female by FINA points
  const perfPick = (sex, tag) => {
    const t = all.find((x) => x.gender === sex)
    if (!t) return null
    return {
      tag,
      swimmer_id: t.swimmer_id,
      name: t.swimmer_name,
      nationality_code: t.nationality_code,
      photo: t.photo,
      sub: t.event_name,
      value: t.fina_points ? formatPoints(t.fina_points) : '',
      valueLabel: '',
    }
  }

  return (
    <div className="pad">
      <FeaturedCards picks={[perfPick('M', 'Men'), perfPick('F', 'Women')]} sideBySide stackOnPhone />
      {(
        <div style={{ marginBottom: 28 }}>
          <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', marginBottom: 10 }}>
            <div className="kicker">Top performances — highest World Aquatics points</div>
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              {mixedRegions && (
                <Seg
                  options={[{ value: 'all', label: 'All' }, { value: 'arab', label: 'Arab' }]}
                  value={perfScope}
                  onChange={setPerfScope}
                />
              )}
              {raw.some((t) => t.gender === 'M') && raw.some((t) => t.gender === 'F') && (
                <Seg
                  options={[{ value: 'overall', label: 'Overall' }, { value: 'M', label: 'Men' }, { value: 'F', label: 'Women' }]}
                  value={perfGender}
                  onChange={setPerfGender}
                />
              )}
            </div>
          </div>
          {performers.length === 0 ? (
            <Empty label="No performances for this filter" hint="Try another filter above." />
          ) : (
            /* the list uses the page width: two balanced columns on a laptop
               (1–15 beside 16–30); on a phone the event drops under the name
               so neither is cut */
            <div className="am-top-list">
              {performers.map((t, i) => (
                <div key={i} className="am-top-item row-link" style={{ cursor: 'pointer' }} {...rowLink(() => navigate(`/swimmers/${t.swimmer_id}`))}>
                  <div className="am-top-row">
                    <span className="asw-num text-muted">{i + 1}</span>
                    <Flag code={t.nationality_code} name={t.swimmer_name} />
                    <span className="am-top-name">{t.swimmer_name}</span>
                    <span className="am-top-event text-muted">{t.event_name}</span>
                    <span className="am-top-pts asw-num">{formatPoints(t.fina_points)}</span>
                  </div>
                  <div className="bar">
                    <div style={{ width: `${Math.round(((t.fina_points || 0) / maxFina) * 100)}%`, background: i < 3 ? 'var(--color-accent)' : 'var(--color-neutral-800)' }} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function OverviewTab({ meetId, stats, arabOnly }) {
  const navigate = useNavigate()
  const [comparison, setComparison] = useState([])
  const [qs, setQs] = useState(null)
  const [qsLoading, setQsLoading] = useState(true)
  const [qsFailed, setQsFailed] = useState(false)
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    let alive = true
    setQsLoading(true)
    setQsFailed(false)
    getQuickStats(meetId, arabOnly ? { arab: 1 } : undefined)
      .then((res) => { if (alive) setQs(res.data) })
      .catch(() => { if (alive) { setQs(null); setQsFailed(true) } })
      .finally(() => { if (alive) setQsLoading(false) })
    getChampionshipComparison(meetId)
      .then((res) => { if (alive) setComparison(list(res.data)) })
      .catch(() => {})
    return () => { alive = false }
  }, [meetId, retry, arabOnly])

  if (qsLoading) return <Loading label="Loading overview" />
  if (qsFailed) return <LoadFailed what="The overview" onRetry={() => setRetry((n) => n + 1)} />
  if (!qs?.championship) {
    return (
      <Empty label="No overview available yet" hint="The overview is built from results. See the events and swims in the Results tab.">
        <Link className="btn btn-secondary" to={`/meets/${meetId}?tab=results`}>Open results</Link>
      </Empty>
    )
  }

  return (
    <div>
      {/* home-page style quick statistics + busiest swimmers widget */}
      <QuickStatsView data={qs} stars={stats?.stars} pad medalsLink={`/meets/${meetId}?tab=medals`} />

      {/* Similarity: the lower half follows the same numbered section + card
          pattern as sections 1–5 above (numbers continue from there) */}
      {(() => {
        let n = 5
        const nations = stats?.countries?.length > 1 ? stats.countries.slice(0, 12) : []
        const clubs = stats?.clubs?.length > 0 ? stats.clubs.slice(0, 12) : []
        const ap = stats?.age_profile?.distribution?.length > 0 ? stats.age_profile : null
        if (!nations.length && !clubs.length && !ap && comparison.length < 2) return null
        // ranked rows with a bar; the two figures sit under real column headers
        const standings = (rows, { entity, key, to, icon, name, color }) => {
          const maxS = Math.max(...rows.map((c) => c.swimmers_count), 1)
          return (
            <div className="am-standings" role="table">
              <div className="am-standings-row am-standings-head" role="row">
                <span role="columnheader" className="am-st-rank">#</span>
                <span role="columnheader" className="am-st-name">{entity}</span>
                <span aria-hidden="true" className="am-st-bar" />
                <span role="columnheader" className="am-st-num">Swimmers</span>
                <span role="columnheader" className="am-st-num hide-mobile">Results</span>
              </div>
              {rows.map((c, i) => {
                const href = to(c)
                return (
                  <div key={key(c) || i} role="row" className={`am-standings-row${href ? ' row-link' : ''}`}
                    {...rowLink(href ? () => navigate(href) : null)} style={{ cursor: href ? 'pointer' : 'default' }}>
                    <span role="cell" className="am-st-rank asw-num">{i + 1}</span>
                    <span role="cell" className="am-st-name">{icon(c)}<span title={name(c)}>{name(c)}</span></span>
                    <span aria-hidden="true" className="am-st-bar"><i style={{ width: `${(c.swimmers_count / maxS) * 100}%`, background: color }} /></span>
                    <span role="cell" className="am-st-num asw-num" style={{ fontWeight: 800 }}>{formatNumber(c.swimmers_count)}</span>
                    <span role="cell" className="am-st-num asw-num hide-mobile">{formatNumber(c.results_count)}</span>
                  </div>
                )
              })}
            </div>
          )
        }
        return (
          <div className="container pad" style={{ display: 'grid', gap: 16, marginTop: -24, paddingTop: 0, paddingBottom: 40 }}>
            {/* participating nations — countries ranked by swimmers entered
                (only meaningful for international meets with ≥2 nations) */}
            {nations.length > 0 && (
              <>
                <SectionBar n={++n} title="Participating nations" />
                <Panel title={`${stats.countries.length} countries · ranked by swimmers entered`}>
                  {standings(nations, {
                    entity: 'Country', key: (c) => c.nationality__code, color: 'var(--color-accent-2)',
                    to: (c) => (c.nationality__id ? `/countries/${c.nationality__id}` : null),
                    icon: (c) => <Flag code={c.nationality__code} name={c.nationality__name} />,
                    name: (c) => c.nationality__name,
                  })}
                </Panel>
              </>
            )}

            {/* club standings — clubs ranked by swimmers entered */}
            {clubs.length > 0 && (
              <>
                <SectionBar n={++n} title="Club standings" />
                <Panel title="Clubs ranked by swimmers entered">
                  {standings(clubs, {
                    entity: 'Club', key: (c) => c.team, color: 'var(--color-accent-500)',
                    to: (c) => (c.team_id ? `/teams/${c.team_id}` : null),
                    icon: (c) => <ClubLogo logo={c.team_logo} name={c.team} size={24} />,
                    name: (c) => c.team,
                  })}
                </Panel>
              </>
            )}

            {/* age distribution of entered swimmers */}
            {ap && (() => {
              const maxC = Math.max(...ap.distribution.map((d) => d.count), 1)
              const ends = [['Youngest', ap.youngest], ['Oldest', ap.oldest]].filter(([, arr]) => (arr || []).length > 0)
              return (
                <>
                  <SectionBar n={++n} title="Age profile" />
                  <div className={ends.length > 0 ? 'am-age-grid' : undefined}>
                    <Panel title={`Age distribution · average ${ap.average} · ${formatNumber(ap.known_count)} swimmers with known age`}>
                      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 4, height: 150, borderBottom: '1px solid var(--color-neutral-300)' }}>
                        {ap.distribution.map((d) => (
                          <div key={d.age} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'flex-end', height: '100%', minWidth: 0 }}>
                            <span className="asw-num" style={{ fontSize: 11, fontWeight: 800, color: 'var(--color-accent)', marginBottom: 3 }}>{d.count}</span>
                            <div style={{ width: '72%', maxWidth: 30, height: `${Math.max(3, (d.count / maxC) * 110)}px`, background: 'var(--color-accent-800)', borderRadius: 0 }} />
                            <span className="asw-num" style={{ fontSize: 11, color: 'var(--color-neutral-700)', marginTop: 5 }}>{d.age}</span>
                          </div>
                        ))}
                      </div>
                    </Panel>
                    {ends.map(([lbl, arr]) => (
                      <Panel key={lbl} title={`${lbl} swimmers`}>
                        {arr.map((s) => (
                          <div key={s.swimmer_id} className="hair-b" style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, minWidth: 0 }}>
                            <Flag code={s.nationality_code} name={s.nationality} />
                            {/* Fitts's Law: a real link, 40px tall */}
                            <Link to={`/swimmers/${s.swimmer_id}`} style={{ flex: 1, minWidth: 0, fontWeight: 600, color: 'inherit', textDecoration: 'none', padding: '10px 0', lineHeight: '20px', overflowWrap: 'anywhere' }}>{s.swimmer_name}</Link>
                            <span className="asw-num" style={{ flex: 'none', fontWeight: 800, color: 'var(--color-accent-800)' }}>{s.age}<span className="micro" style={{ marginLeft: 4, textTransform: 'none', letterSpacing: 0 }}>yrs</span></span>
                          </div>
                        ))}
                      </Panel>
                    ))}
                  </div>
                </>
              )
            })()}

      {/* comparison with previous editions */}
      {comparison.length > 1 && (
        <>
          <SectionBar n={++n} title="Compare with previous editions" />
          <Panel title="Same classification, same pool type">
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th>Championship</th>
                  <th>Host</th>
                  <th className="num">Year</th>
                  <th className="num">Swimmers</th>
                  <th className="num">Countries</th>
                  <th className="num">Events</th>
                  <th className="num">Results</th>
                  <th className="num">Best points</th>
                </tr>
              </thead>
              <tbody>
                {comparison.map((ch) => (
                  <tr
                    key={ch.id}
                    className={ch.is_current ? undefined : 'row-link'}
                    style={{ cursor: ch.is_current ? 'default' : 'pointer', background: ch.is_current ? 'var(--color-accent-100)' : undefined }}
                    onClick={() => !ch.is_current && navigate(`/meets/${ch.id}?tab=statistics`)}
                  >
                    <td style={{ fontWeight: ch.is_current ? 700 : 400 }}>
                      {/* Jakob's Law: the meet name is a real link, so the row works from the keyboard */}
                      {ch.is_current ? ch.name : (
                        <Link to={`/meets/${ch.id}?tab=statistics`} style={{ color: 'inherit', textDecoration: 'none' }} onClick={(e) => e.stopPropagation()}>{ch.name}</Link>
                      )}
                      {ch.is_current && <span className="tag tag-accent" style={{ marginLeft: 8 }}>Current</span>}
                    </td>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <Flag code={ch.country_code} name={ch.country} placeholder />
                        <span className="hide-mobile">{ch.country}</span>
                      </div>
                    </td>
                    <td className="num asw-num">{ch.year}</td>
                    <td className="num asw-num">{ch.total_swimmers}</td>
                    <td className="num asw-num">{ch.countries_count}</td>
                    <td className="num asw-num">{ch.total_events}</td>
                    <td className="num asw-num">{ch.total_results}</td>
                    <td className="num asw-num" style={{ fontWeight: 800 }}>{ch.best_fina ? formatPoints(ch.best_fina) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </Panel>
        </>
      )}
          </div>
        )
      })()}
    </div>
  )
}

/* ───────────────────────── Most improved tab ───────────────────────── */

function MostImprovedTab({ meetId, arabOnly }) {
  const navigate = useNavigate()
  const [rows, setRows] = useState(null)
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  const [gender, setGender] = useState('overall')
  const [scope, setScope] = useState('all')

  useEffect(() => {
    let alive = true
    setFailed(false)
    getMostImproved(meetId, arabOnly ? { arab: 1 } : undefined)
      .then((res) => { if (alive) setRows(list(res.data)) })
      .catch(() => { if (alive) { setRows([]); setFailed(true) } })
    return () => { alive = false }
  }, [meetId, retry, arabOnly])

  if (rows === null) return <Loading label="Loading most improved" />
  if (failed) return <LoadFailed what="Most improved swims" onRetry={() => { setRows(null); setRetry((n) => n + 1) }} />

  // Only genuine improvements — swimmers with no previous time never appear
  const allImprovements = rows.filter((s) => !s.is_new_entry)
  const mixedRegions = allImprovements.some((s) => s.is_arab) && allImprovements.some((s) => !s.is_arab)
  // Arab-only scope narrows everything below it, featured cards included
  const improvements = scope === 'arab' ? allImprovements.filter((s) => s.is_arab) : allImprovements
  const filtered = improvements.filter((s) => gender === 'overall' || s.gender === gender)

  // #1 male and female by time drop (list is sorted by improvement)
  const improvedPick = (sex, tag) => {
    const s = improvements.find((x) => x.gender === sex)
    if (!s) return null
    return {
      tag,
      swimmer_id: s.swimmer_id,
      name: s.swimmer_name,
      nationality_code: s.nationality_code,
      photo: s.photo,
      sub: s.event_name,
      value: `−${s.improvement}${String(s.improvement).includes(':') ? '' : 's'}`,
      valueLabel: `${s.previous_best} → ${s.current_time}`,
    }
  }

  return (
    <div className="pad am-list">
      <FeaturedCards picks={[improvedPick('M', 'Men'), improvedPick('F', 'Women')]} />
      <div className="am-list-head">
        <div>
          <div className="kicker">Most improved swimmers</div>
          <div className="am-list-note">Biggest time drops against the swimmer's previous best · {filtered.length} listed</div>
        </div>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
          {mixedRegions && (
            <Seg
              options={[{ value: 'all', label: 'All' }, { value: 'arab', label: 'Arab' }]}
              value={scope}
              onChange={setScope}
            />
          )}
          {allImprovements.some((s) => s.gender === 'M') && allImprovements.some((s) => s.gender === 'F') && (
            <Seg
              options={[{ value: 'overall', label: 'Overall' }, { value: 'M', label: 'Men' }, { value: 'F', label: 'Women' }]}
              value={gender}
              onChange={setGender}
            />
          )}
        </div>
      </div>
      {filtered.length === 0 ? (
        <Empty label="No improvements recorded for this meet" hint="Swimmers who beat a previous best time are listed here." />
      ) : (() => {
        const maxDrop = Math.max(0.01, ...filtered.map((s) => parseFloat(s.improvement) || 0))
        return (
          <div className="mi-grid">
            {filtered.map((s, i) => {
              const drop = parseFloat(s.improvement) || 0
              return (
                // every card is the same grid: rank and name on top, then three
                // labelled figures in three fixed columns, then the bar — so a
                // row of cards lines up edge to edge and figure to figure
                <div key={i} className="mi-card row-link" {...rowLink(() => navigate(`/swimmers/${s.swimmer_id}`))}>
                  <div className="mi-top">
                    <span className="mi-rank asw-num">{i + 1}</span>
                    <span className="mi-who">
                      <span className="mi-name"><Flag code={s.nationality_code} name={s.nationality} /><span>{s.swimmer_name}</span></span>
                      <span className="mi-event">{s.event_name}</span>
                    </span>
                  </div>
                  <div className="mi-figs">
                    <span><span className="mi-lab">Previous</span><span className="mi-val mi-prev asw-time">{s.previous_best}</span></span>
                    <span><span className="mi-lab">New best</span><span className="mi-val asw-time">{s.current_time}</span></span>
                    <span><span className="mi-lab">Drop</span><span className="mi-val mi-drop asw-num">−{s.improvement}{String(s.improvement).includes(':') ? '' : ' s'}</span></span>
                  </div>
                  <div className="bar mi-bar"><div style={{ width: `${Math.max(4, Math.round((drop / maxDrop) * 100))}%` }} /></div>
                </div>
              )
            })}
          </div>
        )
      })()}
    </div>
  )
}

/* ───────────────────────── Broken records tab ───────────────────────── */

const BROKEN_SCOPE_LABEL = { arab: 'Arab records', gcc: 'GCC records', national: 'National records' }
const BROKEN_SCOPE_COLOR = { arab: 'var(--color-accent-800)', gcc: 'var(--asw-silver)', national: 'var(--color-accent-800)' }

function RecordsBrokenTab({ meetId, arabOnly }) {
  const navigate = useNavigate()
  const [rows, setRows] = useState(null)
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  const [gender, setGender] = useState('ALL')

  useEffect(() => {
    let alive = true
    setFailed(false)
    getRecordsBroken(meetId, arabOnly ? { arab: 1 } : undefined)
      .then((res) => { if (alive) setRows(list(res.data)) })
      .catch(() => { if (alive) { setRows([]); setFailed(true) } })
    return () => { alive = false }
  }, [meetId, retry, arabOnly])

  if (rows === null) return <Loading label="Computing broken records" />
  if (failed) return <LoadFailed what="Broken records" onRetry={() => { setRows(null); setRetry((n) => n + 1) }} />
  if (rows.length === 0) return <Empty label="No records were broken at this meet" hint="Open the Results tab to see every swim." />

  const genderOptions = [
    { value: 'ALL', label: 'All' },
    ...['M', 'F', 'X'].filter((g) => rows.some((r) => r.gender === g))
      .map((g) => ({ value: g, label: GENDER_LABEL[g] || 'Mixed' })),
  ]
  const filtered = gender === 'ALL' ? rows : rows.filter((r) => r.gender === gender)

  // Group: Arab → GCC → National (one block per country)
  const groups = []
  filtered.forEach((r) => {
    const key = r.scope === 'national' ? `national-${r.country_code}` : r.scope
    let g = groups.find((x) => x.key === key)
    if (!g) {
      g = {
        key,
        scope: r.scope,
        label: r.scope === 'national'
          ? `${r.country} national records`
          : BROKEN_SCOPE_LABEL[r.scope] || r.scope,
        rows: [],
      }
      groups.push(g)
    }
    g.rows.push(r)
  })

  return (
    <div className="pad">
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 12, marginBottom: 16 }}>
        <Seg options={genderOptions} value={gender} onChange={setGender} />
      </div>
      <div className="micro" style={{ marginBottom: 18, textTransform: 'none', letterSpacing: 0, fontSize: 12 }}>
        Individual and relay records — computed automatically by comparing this meet's swims against the best times on record before the meet (same pool).
      </div>
      {filtered.length === 0 && <Empty label="No records broken for this filter" hint="Try another filter above." />}
      {groups.map((g) => {
        const c = BROKEN_SCOPE_COLOR[g.scope] || 'var(--color-accent)'
        return (
          <div key={g.key} style={{ marginBottom: 32 }}>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, paddingBottom: 6, borderBottom: `2px solid ${c}`, marginBottom: 2 }}>
              <span className="tag" style={{ background: c, color: '#fff', border: 0 }}>{g.label.toUpperCase()}</span>
            </div>
            {g.rows.map((r, i) => (
              <div
                key={i}
                className={r.is_relay_team ? 'rb-card asw-fade-up' : 'rb-card asw-fade-up row-link'}
                style={{
                  borderLeft: `4px solid ${c}`,
                  background: 'linear-gradient(145deg, #1b406a 0%, #0e2744 48%, #071628 100%)',
                  borderRadius: 14,
                  boxShadow: '0 12px 24px -8px rgba(4,13,28,0.65), 0 2px 5px rgba(4,13,28,0.45), inset 0 1px 0 rgba(255,255,255,0.16), inset 0 -3px 8px rgba(0,0,0,0.38)',
                  color: '#fff',
                  cursor: r.is_relay_team ? 'default' : 'pointer',
                  animationDelay: `${Math.min(i * 40, 320)}ms`,
                }}
                {...rowLink(r.is_relay_team ? null : () => navigate(`/swimmers/${r.swimmer_id}`))}
              >
                {/* Line 1 — event + gender + new time */}
                <div style={{ display: 'flex', alignItems: 'baseline', gap: 12 }}>
                  <div style={{ flex: 1, minWidth: 0, display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 16, letterSpacing: '0.02em', whiteSpace: 'nowrap', color: '#fff' }}>
                      {r.event_name}
                    </span>
                    <span className={`tag ${r.gender === 'F' ? 'tag-accent-2' : r.gender === 'X' ? 'tag-neutral' : 'tag-accent'}`} style={{ flex: 'none' }}>
                      {GENDER_LABEL[r.gender] || 'Mixed'}
                    </span>
                    {r.is_relay_team && <span className="tag tag-outline" style={{ flex: 'none' }}>Relay</span>}
                  </div>
                  <span className="asw-time asw-fast" style={{ fontSize: 20, fontWeight: 700, flex: 'none' }}>{r.time}</span>
                </div>
                {/* Line 2 — swimmer / team */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6 }}>
                  <Flag code={r.nationality_code} name={r.swimmer_name} />
                  <span style={{ fontWeight: 700, fontSize: 14, color: '#fff' }}>{r.swimmer_name}</span>
                </div>
                {/* Line 3 — previous record (tinted inset for contrast) */}
                <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap', marginTop: 10, padding: '7px 10px', borderRadius: 'var(--radius-sm, 6px)', background: 'rgba(255,255,255,0.08)', fontSize: 12, color: 'rgba(255,255,255,0.72)' }}>
                  <span className="micro" style={{ flex: 'none', color: 'rgba(255,255,255,0.6)' }}>Previous</span>
                  <span className="asw-time" style={{ fontWeight: 700, color: '#fff' }}>{r.previous_time}</span>
                  <span className="asw-num" style={{ color: 'var(--asw-fast, var(--asw-fast))', fontWeight: 700 }}>
                    −{(r.improvement_centiseconds / 100).toFixed(2)}s
                  </span>
                  {r.previous_holder && (
                    <span style={{ minWidth: 0 }}>
                      {r.previous_holder}{r.previous_date ? ` · ${formatDate(r.previous_date)}` : ''}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )
      })}
    </div>
  )
}

/* ─────────────────────────── Program tab ─────────────────────────── */

const PROGRAM_GENDER = { M: 'Men', F: 'Women', X: 'Mixed' }

const PROGRAM_SESSION = { HEATS: 'Heats', SEMIS: 'Semifinals', FINALS: 'Finals' }
const PROGRAM_TIME_OF_DAY = { MORNING: 'Morning', EVENING: 'Evening' }
const SESSION_SORT = ['HEATS', 'SEMIS', 'FINALS', '']
// A program line says who swims once: the tag takes the category's own word
// ("Girl's 13-14" → Girls) and the category column keeps only the age group.
const GENDER_WORD = /\b(boy|girl|men|women|mixed)(?:['‘’]s|s['‘’]|s)?\b/i
const programGender = (it) => {
  const w = (String(it.age_category || '').match(GENDER_WORD) || [])[1]
  if (w) return { boy: 'Boys', girl: 'Girls', men: 'Men', women: 'Women', mixed: 'Mixed' }[w.toLowerCase()]
  return PROGRAM_GENDER[it.gender]
}
const programAge = (cat, ageGroup) => {
  const age = displayCategory(cat || '').replace(/\b(boys?|girls?|men|women|mixed)(?:['‘’]s|s['‘’])?\b/gi, '').replace(/\s+/g, ' ').trim()
  return age || (ageGroup ? 'All ages' : 'Open')
}

function ProgramTab({ meetId, isAdmin, resultEvents, ageGroup = false }) {
  const [, setSearchParams] = useSearchParams()
  const [days, setDays] = useState(null)
  const [failed, setFailed] = useState(false)
  const [dayIdx, setDayIdx] = useState(0)
  const [upMsg, setUpMsg] = useState('')
  const [uploading, setUploading] = useState(false)
  const pdfRef = React.useRef(null)

  const load = () => {
    setFailed(false)
    getMeetProgram(meetId)
      .then((res) => setDays(res.data?.days || []))
      .catch(() => { setDays([]); setFailed(true) })
  }
  useEffect(load, [meetId])

  // Upload a whole program / start-list PDF; the parser splits it across the
  // meet's days on its own. (Per-day uploads live in the editor below.)
  const uploadProgramPdf = async (file) => {
    if (!file) return
    setUploading(true); setUpMsg('')
    try {
      const fd = new FormData(); fd.append('file', file)
      const res = await uploadBulletin(meetId, fd)
      const d = res.data || {}
      setUpMsg(!d.items_detected
        ? 'No events could be read from this PDF. Open the editor below to add them by hand.'
        : `Read ${d.items_detected} events — ${d.program_items_created} added across day(s) ${(d.days || []).join(', ') || 1}.`)
      load()
    } catch (err) {
      setUpMsg(err?.response?.data?.error || 'That file could not be read as a program. Make sure it is the program / start-list PDF.')
    } finally {
      setUploading(false)
      if (pdfRef.current) pdfRef.current.value = ''
    }
  }

  if (days === null) return <Loading label="Loading program" />
  if (failed) return <LoadFailed what="The program" onRetry={() => { setDays(null); load() }} />
  const hasItems = days.some((d) => d.items.length > 0)

  // an item links to Results only when that event+gender actually has results
  const hasResults = (it) => (resultEvents || []).some(
    (e) => String(e.event_id) === String(it.event) && e.gender === it.gender,
  )
  const openResults = (it) => setSearchParams({ tab: 'results', event: String(it.event), gender: it.gender })

  // group a day's items into sessions (Heats → Semifinals → Finals → unscheduled)
  const sessionsOf = (d) => {
    // a session swum in two sittings (morning and evening) is two cards
    const TOD = ['MORNING', 'EVENING', '']
    const groups = new Map()
    d.items.forEach((it) => {
      const key = `${it.session || ''}|${it.time_of_day || ''}`
      if (!groups.has(key)) groups.set(key, [])
      groups.get(key).push(it)
    })
    const part = (k, n) => k.split('|')[n]
    return [...groups.entries()].sort((a, b) =>
      (TOD.indexOf(part(a[0], 1)) - TOD.indexOf(part(b[0], 1)))
      || (SESSION_SORT.indexOf(part(a[0], 0)) - SESSION_SORT.indexOf(part(b[0], 0))))
  }
  const sessionTitle = (key) => {
    const [sess, tod] = key.split('|')
    return [PROGRAM_TIME_OF_DAY[tod], PROGRAM_SESSION[sess]].filter(Boolean).join(' · ') || 'Races'
  }

  // Chunking: one day at a time, its sessions side by side as cards
  const day = days[Math.min(dayIdx, days.length - 1)]
  const daySessions = day ? sessionsOf(day) : []
  const dayDone = day ? day.items.filter(hasResults).length : 0
  return (
    <div className="pad-lg">
      {/* Von Restorff: one obvious way to bring in the whole program as a PDF,
          right where the program lives (separate from the results importer). */}
      {isAdmin && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: 18 }}>
          <label className="btn btn-primary" style={{ cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            {uploading ? 'Reading program…' : 'Upload program PDF'}
            <input ref={pdfRef} type="file" accept="application/pdf,.pdf" className="sr-only" disabled={uploading}
              onChange={(e) => uploadProgramPdf(e.target.files?.[0])} />
          </label>
          <span style={{ fontSize: 12, color: 'var(--color-neutral-700)' }}>
            Reads the full program / start-list and splits it across the meet days. One PDF at a time.
          </span>
          {upMsg && <span role="status" style={{ fontSize: 12, color: 'var(--asw-fast)', flexBasis: '100%' }}>{upMsg}</span>}
        </div>
      )}
      {hasItems ? (
        <div className="pg" style={{ marginBottom: isAdmin ? 26 : 0 }}>
          {days.length > 1 && (
            <div className="pg-days" role="tablist" aria-label="Days">
              {days.map((d, i) => (
                <button key={d.day} type="button" role="tab" aria-selected={i === dayIdx}
                  className={`pg-day${i === dayIdx ? ' on' : ''}`} onClick={() => setDayIdx(i)}>
                  <span className="pg-day-n">Day {d.day}</span>
                  <span className="pg-day-d asw-num">{formatDate(d.date)}</span>
                  <span className="pg-day-c asw-num">{d.items.length ? `${d.items.length} race${d.items.length === 1 ? '' : 's'}` : 'Rest day'}</span>
                </button>
              ))}
            </div>
          )}
          <div className="pg-summary">
            <div>
              <span className="pg-title">Day {day.day}</span>
              <span className="pg-date asw-num">{formatDate(day.date)}</span>
            </div>
            {day.items.length > 0 && (
              <div className="pg-facts asw-num">
                <span><b>{day.items.length}</b> races</span>
                {Object.entries(day.items.reduce((acc, it) => (it.session ? { ...acc, [it.session]: (acc[it.session] || 0) + 1 } : acc), {}))
                  .sort((a, b) => SESSION_SORT.indexOf(a[0]) - SESSION_SORT.indexOf(b[0]))
                  .map(([k, n]) => <span key={k}><b>{n}</b> {PROGRAM_SESSION[k].toLowerCase()}</span>)}
                <span><b>{dayDone}</b> with results</span>
              </div>
            )}
          </div>
          {day.items.length > 0 ? (
            <div className="pg-sessions">
              {daySessions.map(([session, items]) => (
                <section key={session || 'none'} className="pg-card">
                  <header className="pg-card-head">
                    <span>{sessionTitle(session)}</span>
                  </header>
                  <div className="pg-cols" aria-hidden="true">
                    <span>#</span><span>Event</span><span>Category</span><span>Gender</span><span />
                  </div>
                  {items.map((it, i) => {
                    const linked = hasResults(it)
                    return (
                      <div key={it.id || `${it.event}-${i}`}
                        className={`pg-row${linked ? ' row-link' : ''}`}
                        {...rowLink(linked ? () => openResults(it) : null)}
                        title={linked ? 'View results' : undefined}>
                        <span className="pg-n asw-num">{i + 1}</span>
                        <span className="pg-ev">
                          {it.event_name}
                        </span>
                        <span className="pg-cat">{programAge(it.age_category, ageGroup)}</span>
                        <span className={`pg-g pg-g-${it.gender}`}>{programGender(it)}</span>
                        <span className="pg-st">{linked ? <>Results <span aria-hidden="true">›</span></> : <span className="pg-st-0">Scheduled</span>}</span>
                      </div>
                    )
                  })}
                </section>
              ))}
            </div>
          ) : (
            <div className="pg-rest">Rest day — no races scheduled.</div>
          )}
        </div>
      ) : (
        !isAdmin && (
          <Empty label="The day-by-day program has not been published for this meet" hint="The events that were swum are listed in the Results tab.">
            <button type="button" className="btn btn-secondary" onClick={() => setSearchParams({ tab: 'results' }, { replace: true })}>Open results</button>
          </Empty>
        )
      )}
      {isAdmin && (
        <ProgramEditorToggle meetId={meetId} resultEvents={resultEvents} onSaved={load} />
      )}
    </div>
  )
}

function ProgramEditorToggle({ meetId, resultEvents, onSaved }) {
  const [mode, setMode] = useState('dropdown') // 'dropdown' | 'dragdrop'
  return (
    <div>
      {/* Von Restorff + Similarity: a view switch uses the site's segmented
          control, leaving "Save program" as the only primary button here */}
      <div style={{ marginBottom: 10 }}>
        <Seg
          options={[{ value: 'dropdown', label: 'Dropdown editor' }, { value: 'dragdrop', label: 'Drag & drop editor' }]}
          value={mode}
          onChange={setMode}
        />
      </div>
      {mode === 'dropdown' ? (
        <MeetProgramEditor champId={meetId} onSaved={onSaved} />
      ) : (
        <DragDropMeetProgramEditor champId={meetId} resultEvents={resultEvents} onSaved={onSaved} />
      )}
    </div>
  )
}

/* ────────────────────────── Admin: edit meet ─────────────────────── */

function MeetEditPanel({ meet, onSaved, onClose }) {
  const navigate = useNavigate()
  const [deleting, setDeleting] = useState(false)

  const handleDelete = async () => {
    const results = meet.results_count ?? ''
    const msg = results
      ? `Delete "${meet.name}" and its ${results} results? This cannot be undone.`
      : `Delete "${meet.name}"? This cannot be undone.`
    if (!window.confirm(msg)) return
    setDeleting(true)
    try {
      await deleteChampionship(meet.id)
      navigate('/championships')
    } catch {
      notify('Failed to delete the championship')
      setDeleting(false)
    }
  }
  const [form, setForm] = useState({
    name: meet.name || '',
    date: meet.date || '',
    end_date: meet.end_date || '',
    pool: meet.pool || 'LCM',
    location: meet.location || '',
    country: meet.country || '',
    classification: meet.classification || '',
    sub_classification: meet.sub_classification || '',
    website: meet.website || '',
    live_results_url: meet.live_results_url || '',
    registration_url: meet.registration_url || '',
    has_double_podium: !!meet.has_double_podium,
    b_final_no_medals: !!meet.b_final_no_medals,
    heats_category_medals: !!meet.heats_category_medals,
    gender_display: meet.gender_display || '',
    category_gender_map: meet.category_gender_map || {},
  })
  const [photo, setPhoto] = useState(null)
  const [countries, setCountries] = useState([])
  const [classifications, setClassifications] = useState([])
  const [subClassifications, setSubClassifications] = useState([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    getCountries().then((res) => setCountries(list(res.data))).catch(() => {})
    getClassifications().then((res) => setClassifications(list(res.data))).catch(() => {})
  }, [])

  useEffect(() => {
    if (!form.classification) { setSubClassifications([]); return }
    getSubClassifications(form.classification)
      .then((res) => setSubClassifications(list(res.data)))
      .catch(() => setSubClassifications([]))
  }, [form.classification])

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const save = async () => {
    if (!form.name.trim() || !form.date) { setError('Name and start date are required'); return }
    if (form.end_date && form.end_date < form.date) { setError('End date cannot be before the start date'); return }
    setSaving(true)
    setError('')
    try {
      const fd = new FormData()
      fd.append('name', form.name.trim())
      fd.append('date', form.date)
      fd.append('end_date', form.end_date || '')
      fd.append('pool', form.pool)
      fd.append('location', form.location.trim())
      fd.append('country', form.country || '')
      fd.append('classification', form.classification || '')
      fd.append('sub_classification', form.sub_classification || '')
      fd.append('website', form.website.trim())
      fd.append('live_results_url', form.live_results_url.trim())
      fd.append('registration_url', form.registration_url.trim())
      fd.append('has_double_podium', form.has_double_podium ? 'true' : 'false')
      fd.append('b_final_no_medals', form.b_final_no_medals ? 'true' : 'false')
      fd.append('heats_category_medals', form.heats_category_medals ? 'true' : 'false')
      fd.append('gender_display', form.gender_display || '')
      if (form.gender_display === 'all') {
        fd.append('category_gender_map', JSON.stringify(form.category_gender_map || {}))
      }
      if (photo) fd.append('meet_photo', photo)
      const res = await updateChampionship(meet.id, fd)
      onSaved(res.data)
    } catch (err) {
      const d = err.response?.data
      const k = d && typeof d === 'object' ? Object.keys(d)[0] : null
      setError(k && Array.isArray(d[k]) ? `${k}: ${d[k][0]}` : (d?.detail || 'Failed to save changes'))
      setSaving(false)
    }
  }

  return (
    <div className="rule-b" style={{ padding: '16px 32px', background: 'var(--color-surface)' }}>
      <div className="kicker" style={{ marginBottom: 14 }}>Edit meet</div>
      {error && (
        <div role="alert" style={{ border: '1px solid var(--asw-slow)', color: 'var(--asw-slow)', padding: '8px 12px', fontSize: 13, marginBottom: 12 }}>
          {error}
        </div>
      )}
      <div className="grid-2" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, maxWidth: 760 }}>
        <div className="field" style={{ gridColumn: '1 / -1' }}>
          <label htmlFor="meet-f21">Meet name *</label>
          <input id="meet-f21" className="input" type="text" value={form.name} onChange={set('name')} />
        </div>
        <div className="field">
          <label htmlFor="meet-f22">Start date *</label>
          <input id="meet-f22" className="input" type="date" value={form.date} onChange={set('date')} />
        </div>
        <div className="field">
          <label htmlFor="meet-f23">End date</label>
          <input id="meet-f23" className="input" type="date" value={form.end_date} min={form.date || undefined} onChange={set('end_date')} />
        </div>
        <div className="field">
          <label htmlFor="meet-f24">Pool</label>
          <select id="meet-f24" className="select" value={form.pool} onChange={set('pool')}>
            {POOL_TYPES.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="meet-f25">Country</label>
          <select id="meet-f25" className="select" value={form.country} onChange={set('country')}>
            <option value="">—</option>
            {countries.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        <div className="field" style={{ gridColumn: '1 / -1' }}>
          <label htmlFor="meet-f26">Location (city / venue)</label>
          <input id="meet-f26" className="input" type="text" value={form.location} onChange={set('location')} />
        </div>
        <div className="field">
          <label htmlFor="meet-f27">Classification</label>
          <select id="meet-f27" className="select" value={form.classification}
            onChange={(e) => setForm((f) => ({ ...f, classification: e.target.value, sub_classification: '' }))}>
            <option value="">—</option>
            {classifications.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="meet-f28">Sub classification</label>
          <select id="meet-f28" className="select" value={form.sub_classification} disabled={!subClassifications.length} onChange={set('sub_classification')}>
            <option value="">—</option>
            {subClassifications.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="meet-f29">Website</label>
          <input id="meet-f29" className="input" type="url" value={form.website} onChange={set('website')} placeholder="https://…" />
        </div>
        <div className="field">
          <label htmlFor="meet-f30">Live results URL</label>
          <input id="meet-f30" className="input" type="url" value={form.live_results_url} onChange={set('live_results_url')} placeholder="https://…" />
        </div>
        <div className="field">
          <label htmlFor="meet-f31">Registration URL</label>
          <input id="meet-f31" className="input" type="url" value={form.registration_url} onChange={set('registration_url')} placeholder="https://…" />
        </div>
        <div className="field">
          <label>Meet photo</label>
          <CropUpload kind="meet" current={meet.meet_photo} onChange={setPhoto} />
          {photo && <div className="micro" style={{ marginTop: 4, color: 'var(--asw-fast)' }}>Photo ready — press Save changes to upload it</div>}
        </div>
        <div className="field" style={{ gridColumn: '1 / -1' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={form.has_double_podium}
              onChange={(e) => setForm((f) => ({ ...f, has_double_podium: e.target.checked }))}
            />
            Double podium — foreign guest swimmers keep their medals AND host-country swimmers get their own parallel podium (medals recompute on save)
          </label>
        </div>
        {(countries.find((c) => String(c.id) === String(form.country))?.code === 'TUN' || form.b_final_no_medals) && (
          <div className="field" style={{ gridColumn: '1 / -1' }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={form.b_final_no_medals}
                onChange={(e) => setForm((f) => ({ ...f, b_final_no_medals: e.target.checked }))}
              />
              Finale B gets no medals — only Finale A and the open/TC podium award medals
            </label>
          </div>
        )}
        <div className="field" style={{ gridColumn: '1 / -1' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={form.heats_category_medals}
              onChange={(e) => setForm((f) => ({ ...f, heats_category_medals: e.target.checked }))}
            />
            Heats award category medals — each age category gets its own podium in heats, plus finals medals separately (Algerian system)
          </label>
        </div>

        {/* Gender display control */}
        <div className="field" style={{ gridColumn: '1 / -1', marginTop: 8 }}>
          <label htmlFor="meet-f33">Gender display</label>
          <select id="meet-f33" className="select" value={form.gender_display}
            onChange={(e) => {
              const v = e.target.value
              const patch = { gender_display: v }
              // Auto-populate category map with defaults when switching to 'all'
              if (v === 'all' && !Object.keys(form.category_gender_map || {}).length) {
                const cats = (meet.categories || []).filter(Boolean)
                const autoMap = {}
                cats.forEach((c) => { autoMap[c] = 'men' })
                patch.category_gender_map = autoMap
              }
              setForm((f) => ({ ...f, ...patch }))
            }}>
            <option value="">Auto-detect</option>
            <option value="men_women">Men / Women</option>
            <option value="boys_girls">Boys / Girls</option>
            <option value="all">Men / Women / Boys / Girls</option>
          </select>
        </div>
        {form.gender_display === 'all' && (() => {
          const allCats = (meet.categories || []).filter(Boolean).sort(byAgeCategory)
          if (!allCats.length) return null
          const map = form.category_gender_map || {}
          return (
            <div className="field" style={{ gridColumn: '1 / -1' }}>
              <label>Assign categories</label>
              {allCats.map((cat) => (
                <div key={cat} style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 4 }}>
                  <span style={{ fontWeight: 600, fontSize: 13, width: 140 }}>{displayCategory(cat)}</span>
                  <select className="select" aria-label={`Gender display for ${cat}`} style={{ fontSize: 13, padding: '4px 8px' }}
                    value={map[cat] || 'men'}
                    onChange={(e) => setForm((f) => ({
                      ...f, category_gender_map: { ...f.category_gender_map, [cat]: e.target.value }
                    }))}>
                    <option value="men">Men / Women</option>
                    <option value="boys">Boys / Girls</option>
                  </select>
                </div>
              ))}
            </div>
          )
        })()}
      </div>
      <div style={{ display: 'flex', gap: 8, marginTop: 16, flexWrap: 'wrap' }}>
        <button type="button" className="btn btn-primary" onClick={save} disabled={saving || deleting}>
          {saving ? 'Saving…' : 'Save changes'}
        </button>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={saving || deleting}>Cancel</button>
        <button type="button" className="btn btn-secondary" style={{ color: 'var(--asw-slow)', marginLeft: 'auto' }}
          onClick={handleDelete} disabled={saving || deleting}>
          {deleting ? 'Deleting…' : 'Delete meet'}
        </button>
      </div>
    </div>
  )
}

/* ───────────────────────── Compare meets modal ─────────────────────── */

function CompareMeetsModal({ meet, onClose }) {
  const [candidates, setCandidates] = useState([])
  const [otherId, setOtherId] = useState('')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  // Only meets in the same pool are comparable — LCM and SCM times
  // measure different things, so cross-pool comparison is meaningless.
  useEffect(() => {
    getChampionships({ page_size: 500 })
      .then((res) => {
        const all = list(res.data)
        setCandidates(all.filter((c) => c.pool === meet.pool && String(c.id) !== String(meet.id)))
      })
      .catch(() => setCandidates([]))
  }, [meet.id, meet.pool])

  useEffect(() => {
    if (!otherId) { setData(null); return }
    let alive = true
    setLoading(true)
    setError('')
    getHeadToHead(meet.id, otherId)
      .then((res) => { if (alive) setData(res.data) })
      .catch((err) => {
        if (!alive) return
        setData(null)
        setError(err?.response?.data?.detail || 'Could not compare these meets')
      })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [meet.id, otherId])

  const a = data?.a
  const b = data?.b
  const metricRows = a && b ? [
    ['Swimmers', a.swimmers, b.swimmers],
    ['Men / Women', `${a.male} / ${a.female}`, `${b.male} / ${b.female}`, true],
    ['Countries', a.countries, b.countries],
    ['Clubs / Teams', a.clubs, b.clubs],
    ['Events swum', a.events, b.events],
    ['Results', a.results, b.results],
    ['Medals awarded', a.medals, b.medals],
    ['Records broken', a.records_broken, b.records_broken],
    ['Average age', a.avg_age ?? '—', b.avg_age ?? '—', true],
    // plain numbers: the rows are compared numerically to highlight the higher one
    ['Best swim (pts)', a.best_fina ?? '—', b.best_fina ?? '—'],
  ] : []

  const genders = [['M', 'Men'], ['F', 'Women'], ['X', 'Mixed']]

  return (
    <div
      style={{ position: 'fixed', inset: 0, background: 'rgba(8,24,44,0.6)', zIndex: 100, display: 'flex', alignItems: 'flex-start', justifyContent: 'center', padding: '4vh 16px', overflowY: 'auto' }}
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}
    >
      <div role="dialog" aria-modal="true" aria-label="Compare meets" style={{ width: 860, maxWidth: '100%', background: 'var(--color-bg)', borderTop: '4px solid var(--color-box-top)' }}>
        <div className="rule-b" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 24px' }}>
          <strong style={{ fontFamily: 'var(--font-heading)', fontSize: 16 }}>Compare meets</strong>
          <button type="button" onClick={onClose} aria-label="Close" title="Close" style={{ fontSize: 20, lineHeight: 1, border: 'none', background: 'none', cursor: 'pointer', minWidth: 36, minHeight: 36, marginRight: -8 }}>×</button>
        </div>

        <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div>
            <div className="micro" style={{ marginBottom: 6 }}>
              Comparing <strong>{meet.name}</strong> with · same pool only ({meet.pool})
            </div>
            <select className="select" aria-label="Meet to compare with" style={{ width: '100%', maxWidth: 460 }} value={otherId} onChange={(e) => setOtherId(e.target.value)}>
              <option value="">Choose a meet…</option>
              {candidates.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} · {(c.date || '').slice(-4)}
                </option>
              ))}
            </select>
          </div>

          {error && <div role="alert" style={{ fontSize: 13, color: 'var(--asw-slow)' }}>{error}</div>}
          {loading && <Loading label="Comparing meets" />}

          {a && b && !loading && (
            <>
              {/* summary head-to-head */}
              <div className="table-scroll">
                <table className="table">
                  <thead>
                    <tr>
                      <th />
                      <th style={{ whiteSpace: 'normal', minWidth: 120 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <Flag code={a.country_code} name={a.country} />
                          <span>{a.name} <span className="asw-num text-muted">({a.year})</span></span>
                        </div>
                      </th>
                      <th style={{ whiteSpace: 'normal', minWidth: 120 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <Flag code={b.country_code} name={b.country} />
                          <span>{b.name} <span className="asw-num text-muted">({b.year})</span></span>
                        </div>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {metricRows.map(([label, va, vb, neutral]) => {
                      const na = Number(va); const nb = Number(vb)
                      const comparable = !neutral && Number.isFinite(na) && Number.isFinite(nb) && na !== nb
                      return (
                        <tr key={label}>
                          <td style={{ fontWeight: 600 }}>{label}</td>
                          <td className="asw-num" style={comparable && na > nb ? { fontWeight: 800, color: 'var(--color-accent-800)' } : {}}>{va}</td>
                          <td className="asw-num" style={comparable && nb > na ? { fontWeight: 800, color: 'var(--color-accent-800)' } : {}}>{vb}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              {/* fastest swims, event by event */}
              {(data.events || []).length > 0 && (
                <div>
                  <div className="kicker" style={{ marginBottom: 4 }}>Fastest swim per event</div>
                  <div className="micro" style={{ marginBottom: 10, textTransform: 'none', letterSpacing: 0, fontSize: 12 }}>
                    Only events swum at both meets · Δ = first meet minus second (negative = faster at {a.name})
                  </div>
                  {genders.map(([g, glabel]) => {
                    const rows = data.events.filter((e) => e.gender === g)
                    if (!rows.length) return null
                    return (
                      <div key={g} style={{ marginBottom: 16 }}>
                        <div className="micro" style={{ marginBottom: 6 }}>{glabel}</div>
                        <div className="table-scroll">
                          <table className="table">
                            <thead>
                              <tr>
                                <th>Event</th>
                                <th className="time">{a.year}</th>
                                <th className="hide-mobile">Swimmer</th>
                                <th className="time">{b.year}</th>
                                <th className="hide-mobile">Swimmer</th>
                                <th className="num">Δ (s)</th>
                              </tr>
                            </thead>
                            <tbody>
                              {rows.map((e) => (
                                <tr key={`${e.event_id}-${e.gender}`}>
                                  <td style={{ fontWeight: 600 }}>{e.event}</td>
                                  <td className="time asw-time" style={e.diff_seconds < 0 ? { color: 'var(--asw-gold)', fontWeight: 700 } : {}}>{e.a_time}</td>
                                  <td className="hide-mobile" style={{ fontSize: 13 }}>
                                    {e.a_swimmer_id && !e.a_is_relay
                                      ? <Link to={`/swimmers/${e.a_swimmer_id}`} style={{ color: 'inherit' }}>{e.a_swimmer}</Link>
                                      : e.a_swimmer}
                                  </td>
                                  <td className="time asw-time" style={e.diff_seconds > 0 ? { color: 'var(--asw-gold)', fontWeight: 700 } : {}}>{e.b_time}</td>
                                  <td className="hide-mobile" style={{ fontSize: 13 }}>
                                    {e.b_swimmer_id && !e.b_is_relay
                                      ? <Link to={`/swimmers/${e.b_swimmer_id}`} style={{ color: 'inherit' }}>{e.b_swimmer}</Link>
                                      : e.b_swimmer}
                                  </td>
                                  <td className="num asw-num" style={{ fontWeight: 700, color: e.diff_seconds === 0 ? 'inherit' : (e.diff_seconds < 0 ? 'var(--asw-fast, var(--asw-fast))' : 'var(--asw-slow, var(--asw-slow))') }}>
                                    {e.diff_seconds > 0 ? '+' : ''}{e.diff_seconds.toFixed(2)}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}

/* ─────────────────────────────── Page ─────────────────────────────── */

/* ────────────────────────── Live results panel ──────────────────────────
   Admin cockpit during a live meet: one tile per meet day; upload a PDF or
   scraped link per session through the normal import pipeline (aimed at
   this meet), watch sessions land, then press "Finish meet". */
// ── Live results day-by-day view ──────────────────────────────────────
function LiveDayView({ meetId, meet, events, isNational, isAdmin }) {
  const [selectedDay, setSelectedDay] = useState(null)
  const [showProgram, setShowProgram] = useState(false)
  const [program, setProgram] = useState(null)
  const dayChipsRef = React.useRef(null)

  // keep the selected day chip in view (phones: today can be off-screen)
  useEffect(() => {
    if (!selectedDay) return
    const t = setTimeout(() => {
      dayChipsRef.current?.querySelector('.active')?.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' })
    }, 60)
    return () => clearTimeout(t)
  }, [selectedDay])
  // deep link from the Live hub: ?event=&gender=&day=&session= auto-opens that event
  const [initParams] = useSearchParams()
  const deepLink = React.useRef({
    event: Number(initParams.get('event')) || null,
    gender: initParams.get('gender') || null,
    day: Number(initParams.get('day')) || null,
    session: initParams.get('session') || null,
  })
  const isDeepTarget = (p) => {
    const d = deepLink.current
    return !!d.event && p.event === d.event
      && (!d.gender || p.gender === d.gender)
      && (!d.session || p.session === d.session)
  }

  useEffect(() => {
    getMeetProgram(meetId).then((res) => setProgram(res.data)).catch(() => setProgram(null))
  }, [meetId])

  const start = new Date(meet.date + 'T00:00:00')
  const end = new Date((meet.end_date || meet.date) + 'T00:00:00')
  const today = siteToday()
  const nDays = Math.max(1, Math.round((end - start) / 86400000) + 1)
  const days = Array.from({ length: nDays }, (_, i) => {
    const d = new Date(start)
    d.setDate(d.getDate() + i)
    return { num: i + 1, date: d, isToday: d.toDateString() === today.toDateString(), isPast: d < today }
  })

  useEffect(() => {
    if (deepLink.current.day) { setSelectedDay(deepLink.current.day); return }
    const todayDay = days.find((d) => d.isToday)
    if (todayDay) setSelectedDay(todayDay.num)
    else {
      const past = days.filter((d) => d.isPast)
      setSelectedDay(past.length ? past[past.length - 1].num : 1)
    }
  }, [])

  const dayProgram = useMemo(() => {
    if (!program?.days || !selectedDay) return []
    return (program.days.find((d) => d.day === selectedDay) || {}).items || []
  }, [program, selectedDay])

  // Sections of the day. When the program says morning / evening, that is the
  // section (a timed final swum at 9 AM belongs to the morning, not under
  // "Evening" because it is a final). Programs without it fall back to rounds.
  const byTimeOfDay = dayProgram.some((p) => p.time_of_day)
  const sessionGroups = useMemo(() => {
    const groups = {}
    dayProgram.forEach((p) => {
      const s = byTimeOfDay ? (p.time_of_day || 'OTHER') : (p.session || 'OTHER')
      if (!groups[s]) groups[s] = { M: [], F: [], X: [] }
      const g = p.gender || 'X'
      groups[s][g].push(p)
    })
    return groups
  }, [dayProgram, byTimeOfDay])

  const sessionLabel = byTimeOfDay
    ? { MORNING: 'Morning session', EVENING: 'Evening session', OTHER: 'Other events' }
    : { HEATS: 'Morning', SEMIS: 'Semi-Finals', FINALS: 'Evening', OTHER: 'Events' }
  const sessionOrder = byTimeOfDay ? ['MORNING', 'EVENING', 'OTHER'] : ['HEATS', 'SEMIS', 'FINALS', 'OTHER']
  const isLateSection = (s) => s === 'FINALS' || s === 'EVENING'

  // Similarity + Proximity: an event swum by several age categories is named
  // once, with one row per category under it — instead of the same event name
  // repeated four times down the column.
  const programRows = (list, compact) => {
    const groups = []
    list.forEach((p) => {
      const key = `${p.event}-${p.gender}`
      const g = groups.find((x) => x.key === key)
      if (g) g.items.push(p); else groups.push({ key, name: p.event_name, items: [p] })
    })
    const row = (p, i, grouped) => (
      <EventRow key={`${p.event}-${p.gender}-${p.session || ''}-${p.age_category || ''}-${i}`} meetId={meetId} programItem={p}
        isNational={isNational} isAdmin={isAdmin} meet={meet} compact={compact} autoOpen={isDeepTarget(p)}
        openCat={programHasCategories} grouped={grouped} />
    )
    return groups.map((g) => (g.items.length === 1 ? row(g.items[0], 0, false) : (
      <div key={g.key} className="prog-event">
        <div className="prog-event-name">{g.name}</div>
        {g.items.map((p, i) => row(p, i, true))}
      </div>
    )))
  }

  // When a meet has real age groups, the uncategorized (blank) program lines
  // are the open/senior (18+) group — label them "Open" instead of leaving
  // them unlabeled, which looks like the oldest group is 15-17.
  const programHasCategories = useMemo(() => {
    if (!program?.days) return false
    return program.days.some((d) => (d.items || []).some((it) => (it.age_category || '').trim()))
  }, [program])

  return (
    <div>
      {/* Admin tools */}
      {isAdmin && (
        <div className="rule-b" style={{ padding: '12px 32px', display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', background: 'var(--color-surface)' }}>
          <Link className="btn btn-primary" to={`/import?championship=${meetId}`}>Import results</Link>
          <button className="btn btn-secondary" onClick={() => setShowProgram((v) => !v)}>
            {showProgram ? 'Hide program' : 'Edit program'}
          </button>
          <label className="btn btn-secondary" style={{ cursor: 'pointer' }}>
            Upload bulletin
            <input type="file" accept=".pdf" className="sr-only" onChange={async (e) => {
              const f = e.target.files?.[0]
              if (!f) return
              try {
                const fd = new FormData(); fd.append('file', f)
                const res = await uploadBulletin(meetId, fd)
                notify(`Bulletin parsed: ${res.data.items_detected} events detected, ${res.data.program_items_created} program items created`)
                getMeetProgram(meetId).then((r) => setProgram(r.data)).catch(() => {})
              } catch { notify('Failed to parse bulletin') }
              e.target.value = ''
            }} />
          </label>
          <label className="btn btn-secondary" style={{ cursor: 'pointer' }}>
            Upload heats
            <input type="file" accept=".pdf,.html,.htm,.xlsx,.xls,.csv" className="sr-only" onChange={async (e) => {
              const f = e.target.files?.[0]
              if (!f) return
              try {
                const fd = new FormData(); fd.append('file', f)
                const res = await quickImport(meetId, fd)
                notify(res.data.message || 'Heats are being imported. Refresh in a few seconds to see results.')
                // Refresh program after a short delay
                setTimeout(() => getMeetProgram(meetId).then((r) => setProgram(r.data)).catch(() => {}), 5000)
              } catch (err) {
                notify(err.response?.data?.error || 'Failed to import heats')
              }
              e.target.value = ''
            }} />
          </label>
        </div>
      )}
      {isAdmin && showProgram && (
        <div className="rule-b pad">
          <MeetProgramEditor champId={meetId} />
        </div>
      )}

      {/* Day selector — app-style chips (matches the Live hub) */}
      <div className="rule-b" ref={dayChipsRef} style={{ padding: '16px 16px 16px', overflowX: 'auto', display: 'flex', gap: 12 }}>
        {days.map((d) => {
          const active = selectedDay === d.num
          return (
            <button key={d.num} type="button" aria-pressed={active}
              onClick={() => setSelectedDay(d.num)}
              className={`live-daychip${active ? ' active' : ''}`}
              style={{
                flex: 'none', minWidth: 84, padding: '10px 12px 8px', borderRadius: 0, cursor: 'pointer',
                textAlign: 'center', position: 'relative', marginTop: 8,
                background: active ? 'var(--color-accent-800)' : '#fff',
                color: active ? '#fff' : 'inherit',
                border: `1.5px solid ${active ? 'var(--color-accent-800)' : 'var(--color-neutral-300)'}`,
                boxShadow: active ? '0 4px 14px rgba(12,35,64,.22)' : 'none',
              }}>
              {d.isToday && (
                <span style={{
                  position: 'absolute', top: -8, left: '50%', transform: 'translateX(-50%)',
                  fontSize: 11, lineHeight: 1.2, fontWeight: 800, letterSpacing: '0.08em', padding: '2px 8px',
                  borderRadius: 0, background: 'var(--asw-slow)', color: '#fff',
                }}>
                  TODAY
                </span>
              )}
              <div style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.08em', opacity: active ? 0.75 : 0.55 }}>
                {d.date.toLocaleDateString('en-GB', { weekday: 'short' })}
              </div>
              <div className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontSize: 20, fontWeight: 800, marginTop: 2, lineHeight: 1 }}>
                {d.date.getDate()}
              </div>
              <div style={{ fontSize: 11, fontWeight: 700, marginTop: 3, opacity: active ? 0.75 : 0.55, letterSpacing: '0.08em' }}>
                DAY {d.num}
              </div>
            </button>
          )
        })}
      </div>

      {/* Program + Results */}
      <div className="live-day-body" style={{ padding: '20px 32px' }}>
        {dayProgram.length > 0 ? (
          sessionOrder.filter((s) => sessionGroups[s]).map((s) => {
            const g = sessionGroups[s]
            const hasMen = g.M.length > 0
            const hasWomen = g.F.length > 0
            const hasMixed = g.X.length > 0
            const hasBothGenders = hasMen && hasWomen

            return (
              <div key={s} style={{ marginBottom: 32 }}>
                <div style={{
                  fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 16,
                  color: isLateSection(s) ? 'var(--color-accent)' : 'var(--color-neutral-700)',
                  textTransform: 'uppercase', letterSpacing: '0.08em',
                  borderBottom: `2px solid ${isLateSection(s) ? 'var(--color-accent)' : 'var(--color-divider)'}`,
                  paddingBottom: 8, marginBottom: 12,
                }}>
                  {sessionLabel[s]}
                </div>

                {hasBothGenders ? (
                  <div className="live-gender-cols" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                    {/* Men column */}
                    <div>
                      <div style={{
                        fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 12,
                        textTransform: 'uppercase', letterSpacing: '0.08em', color: 'var(--color-accent)',
                        marginBottom: 8, paddingBottom: 6, borderBottom: '1px solid var(--color-divider)',
                      }}>Men</div>
                      {programRows(g.M, true)}
                    </div>
                    {/* Women column */}
                    <div>
                      <div style={{
                        fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 12,
                        textTransform: 'uppercase', letterSpacing: '0.08em', color: 'var(--color-accent)',
                        marginBottom: 8, paddingBottom: 6, borderBottom: '1px solid var(--color-divider)',
                      }}>Women</div>
                      {programRows(g.F, true)}
                    </div>
                  </div>
                ) : (
                  /* Single gender or mixed — full width */
                  programRows([...g.M, ...g.F, ...g.X], false)
                )}

                {/* Mixed events below the columns */}
                {hasBothGenders && hasMixed && (
                  <div style={{ marginTop: 12 }}>
                    <div style={{
                      fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 12,
                      textTransform: 'uppercase', letterSpacing: '0.08em', color: 'var(--color-accent)',
                      marginBottom: 8, paddingBottom: 6, borderBottom: '1px solid var(--color-divider)',
                    }}>Mixed</div>
                    {programRows(g.X, false)}
                  </div>
                )}
              </div>
            )
          })
        ) : (
          <ResultsTab meetId={meetId} events={events} isNational={isNational} isAdmin={isAdmin}
            hasOpenPodium={!!meet.has_open_podium} hasDoublePodium={!!meet.has_double_podium}
            hostCode={meet.country_detail?.code} bFinalNoMedals={!!meet.b_final_no_medals}
            heatsCategoryMedals={!!meet.heats_category_medals} genderDisplayMode={meet.gender_display || ''}
            categoryGenderMap={meet.category_gender_map || {}}
            classificationName={meet.classification_name} onDataChanged={() => {}} />
        )}
      </div>
    </div>
  )
}

// DNS/DQ/DNF rows always render after everyone who swam (stable partition)
const isStatusRow = (r) => {
  const t = r.hc_type || ''
  return (t && t !== 'HC' && t !== 'TLD') || !r.time_centiseconds
}
const sinkStatusRows = (arr) => [...arr.filter((r) => !isStatusRow(r)), ...arr.filter(isStatusRow)]

// Keep only rows that belong to this program item's age category (labels can
// differ in case/spacing between the programme and the results import)
const normCat = normCategory
const filterByCategory = (arr, ageCategory) => {
  const want = normCat(ageCategory)
  if (!want) {
    // Blank-category program row (e.g. a bulletin catch-all line). Show only
    // the genuinely uncategorized rows so it doesn't dump every category's
    // swimmers lumped together. If the event has no categorized rows at all
    // (a simple single-category meet), show everything.
    const hasCats = arr.some((r) => normCat(r.category))
    return hasCats ? arr.filter((r) => !normCat(r.category)) : arr
  }
  const matched = arr.filter((r) => normCat(r.category) === want)
  if (matched.length > 0) return matched
  // Nothing matched this category. Only fall back to all rows when the data
  // is genuinely category-less (results stored without categories). If the
  // rows DO carry categories, this program item's category simply has no rows
  // in this round (e.g. a group that swam finals but no separate prelims) —
  // return empty so we never leak other categories' swimmers into it.
  return arr.some((r) => normCat(r.category)) ? [] : arr
}

// `grouped`: the row sits under its event's heading, so it is named by its age category
function EventRow({ meetId, programItem: p, isNational, isAdmin, meet, compact, autoOpen, openCat, grouped = false }) {
  const [open, setOpen] = useState(false)
  const [athlete, setAthlete] = useState(null) // swimmer_detail → pop-over card
  const rowRef = React.useRef(null)
  const [tab, setTab] = useState('results') // 'results' or 'heats'
  const [results, setResults] = useState(null)
  const [heats, setHeats] = useState(null)
  const [hasHeats, setHasHeats] = useState(false)
  const [loadFailed, setLoadFailed] = useState(false)

  const loadResults = () => {
    if (results && !loadFailed) { setOpen((v) => !v); return }
    setOpen(true)
    setLoadFailed(false)
    if (loadFailed) setResults(null)
    getChampionshipResults(meetId, { event: p.event, gender: p.gender })
      .then((res) => {
        const data = filterByCategory(Array.isArray(res.data) ? res.data : res.data?.results || [], p.age_category)
        setResults(sinkStatusRows(data))
      })
      .catch(() => { setResults([]); setLoadFailed(true) })
    // Check if heats exist
    getChampionshipResults(meetId, { event: p.event, gender: p.gender, round_type: 'Prelims' })
      .then((res) => {
        const data = filterByCategory(Array.isArray(res.data) ? res.data : res.data?.results || [], p.age_category)
        if (data.length > 0) { setHasHeats(true); setHeats(data) }
      })
      .catch(() => {})
  }

  // Deep link from the Live hub: expand this event and scroll to it
  useEffect(() => {
    if (!autoOpen) return
    loadResults()
    const t = setTimeout(() => rowRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 400)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const switchTab = (t) => {
    setTab(t)
    if (t === 'heats' && !heats) {
      getChampionshipResults(meetId, { event: p.event, gender: p.gender, round_type: 'Prelims' })
        .then((res) => setHeats(filterByCategory(Array.isArray(res.data) ? res.data : res.data?.results || [], p.age_category)))
        .catch(() => setHeats([]))
    }
  }

  const roundBadge = { HEATS: 'Heats', SEMIS: 'Semis', FINALS: 'Finals' }[p.session] || ''
  const activeData = tab === 'heats' ? heats : results

  // Group heats by heat number (from original_rank pattern or sequential)
  const heatGroups = useMemo(() => {
    if (!heats || heats.length === 0) return []
    // Try to detect heat boundaries: when rank resets to 1 or a lower number
    const groups = []
    let currentHeat = []
    let lastRank = 0
    for (const r of heats) {
      const rank = r.original_rank || 0
      if (currentHeat.length > 0 && rank > 0 && rank <= lastRank && rank <= 3) {
        groups.push(sinkStatusRows(currentHeat))
        currentHeat = []
      }
      currentHeat.push(r)
      if (rank > 0) lastRank = rank
    }
    if (currentHeat.length > 0) groups.push(sinkStatusRows(currentHeat))
    return groups
  }, [heats])

  const renderTable = (data, showMedals = true) => (
    <div style={{ overflowX: 'auto' }}>
      <table className="table" style={{ fontSize: 12, width: '100%' }}>
        <thead>
          <tr>
            <th style={{ width: 32 }}>#</th>
            <th>Swimmer</th>
            <th className="num hide-mobile" style={{ width: 40 }}>Age</th>
            {isNational && <th className="hide-mobile">Team</th>}
            <th className="time" style={{ width: 64 }}>Time</th>
            <th className="num" style={{ width: 44 }}>FINA</th>
          </tr>
        </thead>
        <tbody>
          {data.map((r, i) => (
            <tr key={r.id}>
              <td className="asw-num" style={{ fontWeight: 800, width: 36, minWidth: 36 }}>
                {r.is_hc && !r.time_centiseconds ? '—'
                  : r.is_hc ? <StatusCode raw={r.hc_type || 'HC'} className="tag tag-neutral" />
                  : showMedals && i <= 2 ? <MedalIcon type={['GOLD','SILVER','BRONZE'][i]} size={18} style={{ display: 'block' }} /> : (r.original_rank || i + 1)}
              </td>
              <td style={{ maxWidth: 0, width: '100%' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                  <Flag code={r.nationality_detail?.code || r.swimmer_detail?.nationality_detail?.code} />
                  {/* relay-team rows open nothing, so they are not offered as buttons */}
                  <span
                    className={r.swimmer_detail && !r.swimmer_detail.is_relay_team ? 'row-link' : undefined}
                    role={r.swimmer_detail && !r.swimmer_detail.is_relay_team ? 'button' : undefined}
                    tabIndex={r.swimmer_detail && !r.swimmer_detail.is_relay_team ? 0 : undefined}
                    onClick={(e) => {
                      e.stopPropagation()
                      if (r.swimmer_detail && !r.swimmer_detail.is_relay_team) setAthlete(r.swimmer_detail)
                    }}
                    onKeyDown={(e) => {
                      if ((e.key === 'Enter' || e.key === ' ') && r.swimmer_detail && !r.swimmer_detail.is_relay_team) { e.preventDefault(); setAthlete(r.swimmer_detail) }
                    }}
                    style={{ color: 'inherit', cursor: r.swimmer_detail && !r.swimmer_detail.is_relay_team ? 'pointer' : 'default', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0 }}>
                    {r.swimmer_detail?.name}
                  </span>
                </div>
              </td>
              <td className="num asw-num hide-mobile">{r.age_at_competition || '—'}</td>
              {isNational && <td className="hide-mobile text-muted">{r.team || '—'}</td>}
              <td className="time asw-time">{r.time_centiseconds ? r.formatted_time : <StatusCode raw={r.hc_type} />}</td>
              <td className="num asw-num">{r.fina_points || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )

  return (
    <div ref={rowRef} style={{ marginBottom: 4 }}>
      {athlete && (
        <AthleteMeetCard swimmer={athlete} meet={{ id: Number(meetId), name: meet?.name }} onClose={() => setAthlete(null)} />
      )}
      <div className="row-link" {...rowLink(() => loadResults(), 'button')} aria-expanded={open}
        style={{
          display: 'flex', alignItems: 'center', gap: 8, padding: compact ? '9px 10px' : '11px 14px', cursor: 'pointer',
          background: open ? 'var(--color-accent-100)' : 'var(--color-surface)',
          borderLeft: open ? '3px solid var(--color-accent)' : '3px solid transparent',
          transition: 'background 0.1s', flexWrap: 'wrap',
        }}>
        <span style={{ fontFamily: 'var(--font-heading)', fontWeight: grouped ? 700 : 800, fontSize: compact ? 13 : 14, flex: 1, minWidth: 0 }}>
          {grouped ? (displayCategory(p.age_category) || (meet?.meet_category === 'AGE_GROUP' ? 'All ages' : 'Open')) : p.event_name}
        </span>
        {roundBadge && (
          <span style={{
            fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 0,
            background: 'var(--color-accent-100)', color: 'var(--color-accent)',
            whiteSpace: 'nowrap', flex: 'none',
          }}>{roundBadge}</span>
        )}
        {!grouped && (p.age_category || openCat) && (
          <span style={{
            fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 0,
            background: 'var(--color-accent-100)', color: 'var(--color-accent)',
            whiteSpace: 'nowrap', flex: 'none',
          }}>{displayCategory(p.age_category) || (meet?.meet_category === 'AGE_GROUP' ? 'All ages' : 'Open')}</span>
        )}
        <span style={{ fontWeight: 800, fontSize: 11, color: 'var(--color-accent)', flex: 'none', width: 14, textAlign: 'center' }}>{open ? '▲' : '▼'}</span>
      </div>
      {open && (
        <div style={{ borderLeft: '3px solid var(--color-accent-200)', padding: '10px 0 10px 16px', background: 'var(--color-bg)' }}>
          {/* Results/Heats toggle */}
          {hasHeats && (
            <div style={{ display: 'flex', gap: 0, marginBottom: 10 }}>
              {['results', 'heats'].map((t) => (
                <button key={t} type="button" aria-pressed={tab === t} onClick={(e) => { e.stopPropagation(); switchTab(t) }}
                  style={{
                    padding: '4px 16px', minHeight: 40, fontSize: 11, fontWeight: 800, fontFamily: 'var(--font-heading)',
                    textTransform: 'uppercase', letterSpacing: '0.08em', cursor: 'pointer',
                    border: '1px solid var(--color-accent)',
                    background: tab === t ? 'var(--color-accent)' : 'transparent',
                    color: tab === t ? '#fff' : 'var(--color-accent)',
                    borderRadius: 0,
                  }}>
                  {t === 'results' ? 'Results' : 'Heats'}
                </button>
              ))}
            </div>
          )}

          {activeData === null ? (
            <Loading label="Loading results" />
          ) : loadFailed && tab !== 'heats' ? (
            <div role="alert" style={{ padding: '8px 0', fontSize: 13, color: 'var(--color-neutral-700)', display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              These results could not be loaded.
              <button type="button" className="btn btn-secondary" onClick={(e) => { e.stopPropagation(); loadResults() }}>Try again</button>
            </div>
          ) : activeData.length === 0 ? (
            <div className="micro" style={{ padding: '8px 0', color: 'var(--color-neutral-700)' }}>
              {tab === 'heats' ? 'No heats uploaded yet' : 'No results uploaded yet for this event'}
            </div>
          ) : tab === 'heats' && heatGroups.length > 1 ? (
            /* Heat-by-heat display with sidebar */
            <div style={{ display: 'flex', gap: 12 }}>
              {/* Mini sidebar */}
              <div style={{ flex: 'none', display: 'flex', flexDirection: 'column', gap: 4, position: 'sticky', top: 80 }}>
                {heatGroups.map((_, hi) => (
                  <a key={hi} href={`#heat-${p.event}-${p.gender}-${hi}`} aria-label={`Jump to heat ${hi + 1}`}
                    style={{
                      display: 'inline-flex', alignItems: 'center', justifyContent: 'center', minHeight: 32, minWidth: 32,
                      fontSize: 11, fontWeight: 700, padding: '4px 8px', borderRadius: 0,
                      background: 'var(--color-accent-100)', color: 'var(--color-accent)',
                      textDecoration: 'none', textAlign: 'center', whiteSpace: 'nowrap',
                    }}>
                    H{hi + 1}
                  </a>
                ))}
              </div>
              {/* Heat tables */}
              <div style={{ flex: 1, minWidth: 0 }}>
                {heatGroups.map((heatResults, hi) => (
                  <div key={hi} id={`heat-${p.event}-${p.gender}-${hi}`} style={{ marginBottom: 16 }}>
                    <div style={{
                      fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 11,
                      color: 'var(--color-accent)', textTransform: 'uppercase', letterSpacing: '0.08em',
                      paddingBottom: 4, marginBottom: 4,
                      borderBottom: '1px solid var(--color-divider)',
                    }}>
                      Heat {hi + 1} <span style={{ fontWeight: 400, opacity: 0.6 }}>· {heatResults.length} swimmers</span>
                    </div>
                    {renderTable(heatResults, false)}
                  </div>
                ))}
              </div>
            </div>
          ) : (
            renderTable(activeData, tab === 'results' && p.session === 'FINALS')
          )}
        </div>
      )}
    </div>
  )
}

// Admin sees the live panel from the day before the meet until 3 days after
// the last day (detail serializer dates are ISO YYYY-MM-DD).
function isWithinLiveWindow(meet) {
  const start = new Date(meet.date + 'T00:00:00')
  const end = new Date((meet.end_date || meet.date) + 'T00:00:00')
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return false
  const now = Date.now()
  // Open from the day before the meet through the end of its LAST day; the
  // session-upload panel disappears on its own once the final day is over.
  return now >= start.getTime() - 86400000 && now <= end.getTime() + 86400000
}

function LivePanel({ meet, onFinished }) {
  const [data, setData] = useState(null)
  const [finishing, setFinishing] = useState(false)

  const load = () => {
    getMeetLive(meet.id).then((res) => setData(res.data)).catch(() => setData(null))
  }
  useEffect(load, [meet.id])

  const finish = async () => {
    if (!window.confirm('Finish this meet? It becomes a normal championship (medals recomputed, LIVE badge removed).')) return
    setFinishing(true)
    try {
      await finishLiveMeet(meet.id)
      onFinished()
    } catch {
      notify('Failed to finish the meet')
    } finally {
      setFinishing(false)
    }
  }

  if (!data) return null
  return (
    <div className="rule-b" style={{ padding: '16px 32px', background: 'var(--color-neutral-50, var(--color-neutral-100))' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 12, flexWrap: 'wrap' }}>
        <span className="kicker">Live results</span>
        <span className="micro">
          {formatNumber(data.total_results)} results so far — upload each session below; re-uploading a corrected file never duplicates.
        </span>
        <span style={{ flex: 1 }} />
        {meet.is_live && (
          <button className="btn btn-primary" onClick={finish} disabled={finishing}>
            {finishing ? 'Finishing…' : 'Finish meet'}
          </button>
        )}
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: 12 }}>
        {data.days.map((d) => (
          <div key={d.day} style={{
            border: d.is_today ? '2px solid var(--color-accent-800)' : '1px solid var(--color-neutral-200)',
            borderRadius: 0, padding: '12px 16px',
          }}>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginBottom: 8 }}>
              <span style={{ fontWeight: 800, fontFamily: 'var(--font-heading)' }}>Day {d.day}</span>
              <span className="micro">{formatDate(d.date)}</span>
              {d.is_today && <span className="tag tag-dark" style={{ fontSize: 11 }}>TODAY</span>}
            </div>
            {d.sessions.length === 0 ? (
              <div className="micro" style={{ marginBottom: 10 }}>No sessions uploaded yet</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 10 }}>
                {d.sessions.map((s) => (
                  <div key={s.id} style={{ fontSize: 12, lineHeight: 1.4 }}>
                    <span style={{ fontWeight: 700 }}>{s.round_summary || (s.source === 'LINK' ? 'Scraped' : 'PDF')}</span>
                    {' — '}+{formatNumber(s.results_added)} results
                    {s.label && (
                      <div className="micro" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={s.label}>
                        {s.label}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
            <Link className="btn btn-secondary" style={{ minHeight: 32, fontSize: 12, display: 'inline-flex', alignItems: 'center' }}
              to={`/import?championship=${meet.id}&live_day=${d.day}`}>
              Upload session
            </Link>
          </div>
        ))}
      </div>
    </div>
  )
}

const LIVE_BADGE = (
  <span className="tag" style={{
    verticalAlign: 'middle', background: 'var(--asw-slow)', color: '#fff',
    display: 'inline-flex', alignItems: 'center', gap: 4,
  }}>
    <span style={{
      width: 7, height: 7, borderRadius: '50%', background: '#fff',
      animation: 'pulse 1.4s ease-in-out infinite',
    }} />
    LIVE
  </span>
)

export default function MeetDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const { isAdmin } = useAuth()
  const [meet, setMeet] = useState(null)
  const [stats, setStats] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const [editing, setEditing] = useState(false)
  const [comparing, setComparing] = useState(false)

  const rawTab = searchParams.get('tab') || 'statistics'
  const tab = ['results', 'program', 'medals', 'records', 'pbs', 'top', 'statistics', 'improved', 'gallery'].includes(rawTab) ? rawTab : 'statistics'
  // Meet-wide "Arab only" toggle: carried in the URL so it survives tab
  // switches and deep links; every tab's fetch passes it to the API.
  // Meets whose whole field is Arab (Arab, GCC, National and Regional
  // classifications) get no switch — "Arab swimmers" would equal "All
  // swimmers" there. A double-podium national meet keeps it: that flag
  // exists precisely because foreign guests swim it.
  const domesticField = !!meet && ['Arab', 'GCC', 'National', 'Regional'].includes(meet.classification_name) && !meet.has_double_podium
  const arabOnly = searchParams.get('arab') === '1' && !domesticField
  const arabParam = arabOnly ? { arab: 1 } : undefined
  const setTab = (t) => setSearchParams({ tab: t, ...(arabOnly ? { arab: '1' } : {}) }, { replace: true })
  const setArab = (on) => setSearchParams({ tab: rawTab, ...(on ? { arab: '1' } : {}) }, { replace: true })
  const isHighlights = ['pbs', 'top', 'improved'].includes(tab)

  // ?tab=compare opens the edition-compare modal (it is a modal, not a tab),
  // so deep links land on the comparison instead of silently showing Overview
  useEffect(() => { if (rawTab === 'compare') setComparing(true) }, [rawTab])

  const refreshStats = () => {
    getChampionshipStats(id, arabParam).then((res) => setStats(res.data)).catch(() => { if (!stats) notify('Still could not load. Check your connection.') })
  }

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError(false)
    Promise.allSettled([getChampionship(id), getChampionshipStats(id, arabParam)]).then(([meetRes, statsRes]) => {
      if (!alive) return
      const m = val(meetRes)
      if (!m) { setError(true); setLoading(false); return }
      setMeet(m)
      setStats(val(statsRes))
      setLoading(false)
    })
    return () => { alive = false }
  }, [id])

  // Toggling "Arab only" re-fetches the stats payload (Overview + Highlights
  // read from it); the other tabs re-fetch via their own arab prop.
  useEffect(() => { if (!loading) refreshStats() }, [arabOnly]) // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) return <Loading label="Loading meet" />
  if (error || !meet) {
    return (
      <Empty label="Meet not found" hint="It may have been removed, or the link is wrong.">
        <Link className="btn btn-secondary" to="/championships">All meets</Link>
      </Empty>
    )
  }

  // National/Other meets show team column + club tally; strictly classification-driven
  const isNational = ['National', 'Other'].includes(meet.classification_name)
  const events = stats?.events || []

  // Live mode: meet is currently happening (today is within date range).
  // The date-window fallback applies only to calendar-born meets still waiting
  // for session uploads (is_calendar_only): a meet whose full results were
  // imported is promoted off that flag, so it gets the normal Overview/Results
  // tabs at once instead of the day-by-day live view.
  const meetStart = meet.date ? new Date(meet.date + 'T00:00:00') : null
  const meetEnd = meet.end_date ? new Date(meet.end_date + 'T00:00:00') : meetStart
  const today = siteToday()
  const isLiveMode = meet.is_live || (meet.is_calendar_only && !meet.live_closed && meetStart && meetEnd && today >= meetStart && today <= new Date(meetEnd.getTime() + 86400000))
  // Meet is finished: last day has passed
  const isFinished = meetEnd && today > new Date(meetEnd.getTime() + 86400000)

  return (
    <div className="am-meet">
      {/* Jakob's Law: the way back to the list sits top-left, above the title */}
      <div className="meets-back"><BackLink to="/championships">All meets</BackLink></div>
      {/* header */}
      <div className="pad-lg rule-b meets-head">
        <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
          {/* logo + title are one block that keeps its width: the (admin)
              button row wraps below it instead of squeezing the title into
              mid-word breaks. minWidth 0 keeps the title beside the logo on
              phones. */}
          <div className="am-head-main">
          <MeetLogo photo={meet.meet_photo} name={meet.name} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <h1 className={`meet-title${(meet.name || '').length > 38 ? ' meet-title-long' : ''}`}
              style={{ margin: 0, letterSpacing: '-0.03em' }}>{meet.name}</h1>
            <div style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginTop: 8, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              <span>{formatDateRange(meet.date, meet.end_date)}</span>
              <span className="tag tag-dark" style={{ fontSize: 11 }} title={meet.pool === 'LCM' ? 'Long course' : meet.pool === 'SCM' ? 'Short course' : undefined}>
                {poolLabel(meet.pool)}
              </span>
              {meet.country_detail && <><span style={{ color: 'var(--color-neutral-400)' }}>·</span><span>{meet.country_detail.name}</span></>}
              {meet.is_live && LIVE_BADGE}
              {isAdmin && meet.is_published === false && <span className="tag tag-neutral" style={{ fontSize: 11 }}>Unpublished</span>}
            </div>
            {(meet.participating_countries_detail || []).length > 0 && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
                <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-neutral-700)', textTransform: 'uppercase', letterSpacing: '0.06em' }}>Participating</span>
                {meet.participating_countries_detail.map((p) => (
                  <Link key={p.id} to={`/countries/${p.id}`} title={p.name} aria-label={p.name} style={{ display: 'inline-flex', minHeight: 24, alignItems: 'center' }}>
                    <Flag code={p.code} name={p.name} flagUrl={p.flag_url} />
                  </Link>
                ))}
              </div>
            )}
          </div>
          </div>
          <div className="am-head-actions">
            {/* Compare meets button removed for launch (2026-12-13, user request).
                The modal + ?tab=compare deep link still work; restore by
                putting the button back here. */}
            {isAdmin && (
              <>
                <button type="button" className="btn btn-secondary" onClick={() => setEditing((v) => !v)}>
                  {editing ? 'Close editor' : 'Edit meet'}
                </button>
                <Link className="btn btn-secondary" to={`/import?championship=${id}`}>Import results</Link>
                {/* Upload the whole program / start-list PDF; the parser splits
                    it across the meet days. Sits next to Import results so it's
                    found without opening the Program tab. */}
                <label className="btn btn-secondary" style={{ cursor: 'pointer' }}>
                  Upload program
                  <input type="file" accept="application/pdf,.pdf" className="sr-only" onChange={async (e) => {
                    const f = e.target.files?.[0]; if (!f) return
                    notify('Reading program…')
                    try {
                      const fd = new FormData(); fd.append('file', f)
                      const res = await uploadBulletin(id, fd)
                      const d = res.data || {}
                      notify(d.items_detected
                        ? `Program read: ${d.items_detected} events, ${d.program_items_created} added across day(s) ${(d.days || []).join(', ') || 1}. Open the Program tab to see it.`
                        : 'No events could be read from this PDF — open the Program tab to add them by hand.')
                    } catch (err) {
                      notify(err?.response?.data?.error || 'Could not read that program PDF. Make sure it is the program / start-list.')
                    }
                    e.target.value = ''
                  }} />
                </label>
                <button type="button" className={`btn ${meet.is_published ? 'btn-secondary' : 'btn-primary'}`}
                  style={{ fontSize: 12 }}
                  onClick={async () => {
                    try {
                      await updateChampionship(id, { is_published: !meet.is_published })
                      setMeet({ ...meet, is_published: !meet.is_published })
                    } catch { notify('Failed to update') }
                  }}>
                  {meet.is_published ? 'Unpublish' : 'Publish'}
                </button>
                {/* every action is on screen (asked 2026-11-21); Delete stays last */}
                {meet.classification_name === 'National' && meet.country_detail?.code === 'TUN' && !meet.b_final_no_medals && (
                  <button type="button" className="btn btn-secondary" onClick={async () => {
                    if (!window.confirm('Apply TC rules?\n\n• No medals for Final B (only Final A)\n• Open podium across all categories (fastest 3 overall)\n• Relays unaffected\n\nMedals will be recomputed.')) return
                    try {
                      const res = await applyTC(id)
                      setMeet({ ...meet, has_open_podium: true, b_final_no_medals: true })
                      refreshStats()
                      notify(`TC applied: ${res.data.medals_awarded} medals awarded, ${res.data.categories_inferred} categories inferred`)
                    } catch { notify('Failed to apply TC rules') }
                  }}>
                    Apply TC rules
                  </button>
                )}
                {meet.country_detail?.code === 'TUN' && (
                  // Von Restorff: one primary in the header (Publish); the label carries the ON state
                  <button type="button" className="btn btn-secondary" aria-pressed={!!meet.has_double_podium} onClick={async () => {
                    const enabling = !meet.has_double_podium
                    if (!window.confirm(enabling
                      ? 'Enable double podium?\n\n• Foreign guests keep their medals on the overall podium\n• Tunisian swimmers get their own parallel podium, ignoring foreigners\n• Works even when the first 2-3 finishers are foreigners\n\nMedals will be recomputed.'
                      : 'Disable double podium?\n\nMedals revert to a single overall podium and will be recomputed.')) return
                    try {
                      await updateChampionship(id, { has_double_podium: enabling })
                      setMeet({ ...meet, has_double_podium: enabling })
                      refreshStats()
                      notify(enabling ? 'Double podium enabled — medals recomputed' : 'Double podium disabled — medals recomputed')
                    } catch { notify('Failed to update double podium') }
                  }}>
                    {meet.has_double_podium ? 'Double podium: ON' : 'Double podium'}
                  </button>
                )}
                <button type="button" className="btn btn-secondary" onClick={async () => {
                  if (!window.confirm('Swap first/last names for all swimmers in this meet?\n\nThis converts "Family GIVEN" → "Given FAMILY" (surname uppercase).')) return
                  try {
                    const res = await swapNames(id)
                    const msg = `Swapped ${res.data.renamed} swimmer names` +
                      (res.data.duplicates?.length ? `\n\n${res.data.duplicates.length} duplicate(s) detected — merge them manually` : '')
                    notify(msg)
                    refreshStats()
                  } catch { notify('Failed to swap names') }
                }}>
                  Swap names
                </button>
                <button type="button" className="btn" style={{ borderColor: 'var(--asw-slow)', color: 'var(--asw-slow)' }} onClick={async () => {
                  if (!window.confirm(`Delete "${meet.name}" and all its results, medals, and records? This cannot be undone.`)) return
                  try {
                    await deleteChampionship(id)
                    navigate('/championships')
                  } catch { notify('Failed to delete meet') }
                }}>
                  Delete meet
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      {comparing && <CompareMeetsModal meet={meet} onClose={() => { setComparing(false); if (rawTab === 'compare') setTab('statistics') }} />}

      {isAdmin && isWithinLiveWindow(meet) && (
        <LivePanel meet={meet} onFinished={() => {
          setMeet({ ...meet, is_live: false, live_closed: true })
          refreshStats()
        }} />
      )}

      {isAdmin && editing && (
        <MeetEditPanel
          meet={{ ...meet, categories: stats?.categories || [] }}
          onSaved={(m) => { setMeet(m); setEditing(false) }}
          onClose={() => setEditing(false)}
        />
      )}

      {/* Live mode: day-by-day results only */}
      {isLiveMode && !isFinished ? (
        <LiveDayView meetId={id} meet={meet} events={events} isNational={isNational} isAdmin={isAdmin} />
      ) : (
        <>
          {/* Von Restorff + Fitts's Law: the meet-wide scope is one big, full-
              width two-button switch above the tabs (per boss template), not a
              small toggle tucked in the tab row. Left = everyone, right = Arab. */}
          {!domesticField && (
            <div className="meet-scope-switch">
              <button type="button" className={`meet-scope-btn${!arabOnly ? ' is-active' : ''}`}
                aria-pressed={!arabOnly} onClick={() => setArab(false)}>All swimmers</button>
              <button type="button" className={`meet-scope-btn${arabOnly ? ' is-active' : ''}`}
                aria-pressed={arabOnly} onClick={() => setArab(true)}>Arab swimmers</button>
            </div>
          )}

          {/* Normal mode: full tabs */}
          <div className="rule-b tabbar tabbar-sticky am-tabbar" style={{ padding: '16px 32px', overflowX: 'auto' }}>
            <Seg
              tabs
              options={[
                { value: 'statistics', label: 'Overview' },
                { value: 'results', label: 'Results' },
                { value: 'medals', label: 'Medals' },
                { value: 'records', label: 'Records' },
                { value: 'highlights', label: 'Highlights' },
                { value: 'program', label: 'Program' },
                { value: 'gallery', label: 'Gallery' },
              ]}
              value={isHighlights ? 'highlights' : tab}
              onChange={(v) => setTab(v === 'highlights' ? 'top' : v)}
            />
          </div>

          {/* Chunking + Hick's Law: three ranking lists live under one
              "Highlights" tab (7 tabs instead of 10); old ?tab=pbs|top|improved
              links still land on the right list */}
          {isHighlights && (
            <div className="rule-b meets-subtabs">
              <Seg
                options={[
                  { value: 'top', label: 'Top performances' },
                  { value: 'pbs', label: 'Personal bests' },
                  { value: 'improved', label: 'Most improved' },
                ]}
                value={tab}
                onChange={setTab}
              />
            </div>
          )}

          {tab === 'results' && !stats && <LoadFailed what="The results" onRetry={refreshStats} />}
          {tab === 'results' && stats && (
            <ResultsTab meetId={id} events={events} isNational={isNational} isAdmin={isAdmin} hasOpenPodium={!!meet.has_open_podium}
              hasDoublePodium={!!meet.has_double_podium} hostCode={meet.country_detail?.code}
              bFinalNoMedals={!!meet.b_final_no_medals} heatsCategoryMedals={!!meet.heats_category_medals}
              genderDisplayMode={meet.gender_display || ''} categoryGenderMap={meet.category_gender_map || {}}
              classificationName={meet.classification_name} onDataChanged={refreshStats} arabOnly={arabOnly} />
          )}
          {tab === 'program' && <ProgramTab meetId={id} isAdmin={isAdmin} resultEvents={events} ageGroup={meet?.meet_category === 'AGE_GROUP'} />}
          {tab === 'medals' && <MedalsTab meetId={id} isNational={isNational} arabOnly={arabOnly} />}
          {tab === 'records' && <RecordsBrokenTab meetId={id} arabOnly={arabOnly} />}
          {tab === 'pbs' && <PersonalBestsTab stats={stats} onRetry={refreshStats} />}
          {tab === 'top' && <TopPerformancesTab stats={stats} onRetry={refreshStats} />}
          {tab === 'statistics' && <OverviewTab meetId={id} stats={stats} arabOnly={arabOnly} />}
          {tab === 'improved' && <MostImprovedTab meetId={id} arabOnly={arabOnly} />}
          {tab === 'gallery' && <MeetGallery meetId={id} isAdmin={isAdmin} />}
        </>
      )}
    </div>
  )
}
