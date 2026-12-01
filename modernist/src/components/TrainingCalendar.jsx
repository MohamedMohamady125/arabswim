import { useEffect, useState } from 'react'
import { Modal, Empty, Loading } from './ui'
import { siteTodayISO } from '../utils'
import {
  getTrainingSessions, createTrainingSession,
  updateTrainingSession, deleteTrainingSession,
} from '../api/teams'

const list = (d) => (Array.isArray(d) ? d : d?.results || [])
const pad = (n) => String(n).padStart(2, '0')
const monthKey = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}`
const NAVY = 'var(--color-accent-800)'
const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function fmtTime(t) {
  if (!t) return ''
  const [h, m] = t.split(':').map(Number)
  const am = h < 12
  const hh = h % 12 || 12
  return `${hh}:${pad(m)} ${am ? 'AM' : 'PM'}`
}

function SessionModal({ session, teamId, academyId, onClose, onSaved }) {
  const isNew = !session?.id
  const [form, setForm] = useState({
    date: session?.date || new Date().toISOString().slice(0, 10),
    start_time: (session?.start_time || '17:00').slice(0, 5),
    end_time: (session?.end_time || '').slice(0, 5),
    location: session?.location || '',
    coach_name: session?.coach_name || '',
    group_name: session?.group_name || '',
    age_group: session?.age_group || '',
    notes: session?.notes || '',
  })
  const [repeatWeekly, setRepeatWeekly] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const save = async () => {
    if (!form.date || !form.start_time) { setErr('Date and start time are required'); return }
    setBusy(true); setErr('')
    // Postel's Law: stray spaces around typed text are dropped before saving
    const payload = {
      ...form, end_time: form.end_time || null,
      location: form.location.trim(), coach_name: form.coach_name.trim(),
      group_name: form.group_name.trim(), age_group: form.age_group.trim(), notes: form.notes.trim(),
    }
    if (teamId) payload.team = teamId
    if (academyId) payload.academy = academyId
    try {
      if (isNew) {
        // Optionally repeat the slot on the same weekday for the rest of the month
        const dates = [form.date]
        if (repeatWeekly) {
          const d = new Date(form.date + 'T00:00:00')
          const month = d.getMonth()
          for (;;) {
            d.setDate(d.getDate() + 7)
            if (d.getMonth() !== month) break
            dates.push(`${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`)
          }
        }
        for (const date of dates) await createTrainingSession({ ...payload, date })
      } else {
        await updateTrainingSession(session.id, payload)
      }
      onSaved(isNew ? 'Training session added' : 'Training session saved'); onClose()
    } catch (e2) {
      // plain words next to the form, not raw server JSON
      const d = e2?.response?.data
      const first = d && typeof d === 'object' ? Object.values(d).flat()[0] : d
      setErr(`Could not save the session. ${typeof first === 'string' && first.length < 200 ? first : 'Check the fields and try again.'}`)
    } finally { setBusy(false) }
  }

  const remove = async () => {
    if (!window.confirm('Delete this training session?')) return
    setBusy(true)
    try { await deleteTrainingSession(session.id); onSaved('Training session deleted'); onClose() }
    catch { setErr('Could not delete the session. Please try again.'); setBusy(false) }
  }

  const field = (label, node) => (
    <label style={{ display: 'block', marginBottom: 12 }}>
      <div className="card-kicker" style={{ marginBottom: 4 }}>{label}</div>
      {node}
    </label>
  )

  return (
    <Modal title={isNew ? 'Add training session' : 'Edit training session'} onClose={onClose} width={520}>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0 14px' }}>
        {field('Date', <input className="input" type="date" required value={form.date} onChange={set('date')} style={{ width: '100%' }} />)}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0 8px' }}>
          {field('Start', <input className="input" type="time" required value={form.start_time} onChange={set('start_time')} style={{ width: '100%' }} />)}
          {field('End', <input className="input" type="time" value={form.end_time} onChange={set('end_time')} style={{ width: '100%' }} />)}
        </div>
        {field('Team / group name', <input className="input" value={form.group_name} onChange={set('group_name')} autoComplete="off" placeholder="e.g. First Team" style={{ width: '100%' }} />)}
        {field('Team age', <input className="input" value={form.age_group} onChange={set('age_group')} autoComplete="off" placeholder="e.g. U12, 13-14, Seniors" style={{ width: '100%' }} />)}
        {field('Coach name', <input className="input" value={form.coach_name} onChange={set('coach_name')} autoComplete="off" style={{ width: '100%' }} />)}
        {field('Location', <input className="input" value={form.location} onChange={set('location')} autoComplete="off" placeholder="Pool / venue" style={{ width: '100%' }} />)}
      </div>
      {field('Notes', <textarea className="input" rows={2} value={form.notes} onChange={set('notes')} style={{ width: '100%', resize: 'vertical' }} />)}
      {isNew && (
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 600, color: NAVY, marginBottom: 12, cursor: 'pointer' }}>
          <input type="checkbox" checked={repeatWeekly} onChange={(e) => setRepeatWeekly(e.target.checked)} />
          Repeat weekly on this weekday for the rest of the month
        </label>
      )}
      {err && <div role="alert" style={{ color: 'var(--asw-slow)', fontSize: 13, marginBottom: 10 }}>{err}</div>}
      <div style={{ display: 'flex', gap: 12, justifyContent: 'flex-end' }}>
        {!isNew && <button type="button" className="btn" onClick={remove} disabled={busy} style={{ marginRight: 'auto', color: 'var(--asw-slow)' }}>Delete</button>}
        <button type="button" className="btn" onClick={onClose} disabled={busy}>Cancel</button>
        <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
      </div>
    </Modal>
  )
}

function DayWidget({ dateISO, sessions, canEdit, onClose, onEdit, onAdd }) {
  const dayLabel = new Date(dateISO + 'T00:00:00').toLocaleDateString('en-GB', { weekday: 'long', month: 'long', day: 'numeric' })
  return (
    <Modal title={dayLabel} onClose={onClose} width={440}>
      <div style={{ display: 'grid', gap: 12 }}>
        {sessions.map((s) => (
          <div key={s.id} style={{
            background: 'var(--color-accent-2-100)', border: '1px solid var(--color-accent-2-200)', borderLeft: '4px solid var(--color-accent-800)',
            borderRadius: 0, padding: '12px 16px',
          }}>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, flexWrap: 'wrap' }}>
              <span className="asw-num" style={{ fontWeight: 800, fontSize: 16, color: NAVY }}>
                {fmtTime(s.start_time)}{s.end_time ? ` – ${fmtTime(s.end_time)}` : ''}
              </span>
              {canEdit && (
                <button type="button" className="btn" style={{ marginLeft: 'auto', padding: '2px 12px', fontSize: 12 }}
                  aria-label={`Edit session at ${fmtTime(s.start_time)}`}
                  onClick={() => onEdit(s)}>Edit</button>
              )}
            </div>
            {(s.group_name || s.age_group) && (
              <div style={{ fontWeight: 800, fontSize: 14, color: NAVY, marginTop: 6 }}>
                {s.group_name}{s.age_group ? ` (${s.age_group})` : ''}
              </div>
            )}
            <div style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginTop: 4, display: 'grid', gap: 2 }}>
              {s.coach_name && <div>Coach: <span style={{ fontWeight: 700, color: NAVY }}>{s.coach_name}</span></div>}
              {s.location && <div>Location: <span style={{ fontWeight: 700, color: NAVY }}>{s.location}</span></div>}
              {s.notes && <div style={{ marginTop: 2 }}>{s.notes}</div>}
            </div>
          </div>
        ))}
      </div>
      {canEdit && (
        <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 14 }}>
          <button type="button" className="btn btn-primary" onClick={onAdd}>+ Add session</button>
        </div>
      )}
    </Modal>
  )
}

export default function TrainingCalendar({ teamId, academyId, zoneId, canEdit }) {
  const [month, setMonth] = useState(() => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1) })
  const [sessions, setSessions] = useState([])
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [notice, setNotice] = useState('') // Peak-End Rule: confirm a save/delete after the modal closes
  const [modal, setModal] = useState(null) // { session } | { session: null, date }
  const [dayView, setDayView] = useState(null) // ISO date whose sessions are shown in the widget
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    let alive = true
    setLoading(true); setFailed(false)
    const params = { month: monthKey(month) }
    if (teamId) params.team = teamId
    if (academyId) params.academy = academyId
    if (zoneId) params.zone = zoneId
    getTrainingSessions(params)
      .then((res) => alive && setSessions(list(res.data)))
      .catch(() => { if (alive) { setSessions([]); setFailed(true) } })
      .finally(() => alive && setLoading(false))
    return () => { alive = false }
  }, [teamId, academyId, zoneId, month, refresh])

  const byDate = {}
  for (const s of sessions) (byDate[s.date] = byDate[s.date] || []).push(s)

  // Monday-first calendar grid
  const first = new Date(month.getFullYear(), month.getMonth(), 1)
  const daysInMonth = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate()
  const lead = (first.getDay() + 6) % 7
  const cells = []
  for (let i = 0; i < lead; i++) cells.push(null)
  for (let d = 1; d <= daysInMonth; d++) cells.push(d)
  while (cells.length % 7) cells.push(null)
  const todayISO = siteTodayISO()
  const iso = (d) => `${month.getFullYear()}-${pad(month.getMonth() + 1)}-${pad(d)}`

  const monthLabel = month.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })
  const shift = (n) => { setNotice(''); setMonth((m) => new Date(m.getFullYear(), m.getMonth() + n, 1)) }

  const navBtn = { border: '1px solid var(--color-accent-200)', background: '#fff', borderRadius: 0, width: 34, height: 34, cursor: 'pointer', fontWeight: 800, color: NAVY, fontSize: 16 }

  return (
    <div style={{ background: '#fff', border: '1px solid var(--color-neutral-300)', borderTop: '3px solid var(--color-box-top)', borderRadius: 0, padding: '16px 16px 20px',  }}>
      {/* Header: month nav + add */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 14, flexWrap: 'wrap' }}>
        <button type="button" style={navBtn} onClick={() => shift(-1)} aria-label="Previous month" title="Previous month">‹</button>
        <div style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 20, color: NAVY, minWidth: 170, textAlign: 'center' }}>{monthLabel}</div>
        <button type="button" style={navBtn} onClick={() => shift(1)} aria-label="Next month" title="Next month">›</button>
        <div style={{ flex: 1 }} />
        {canEdit && (
          <button type="button" className="btn btn-primary" onClick={() => setModal({ session: null })}>+ Add session</button>
        )}
      </div>
      {notice && <div role="status" style={{ fontSize: 13, fontWeight: 700, color: NAVY, marginBottom: 10 }}>{notice}.</div>}

      {loading ? <Loading label="Loading training calendar" /> : failed ? (
        <Empty label="Could not load the training calendar" hint="Check your connection, then change the month or reload the page to try again." />
      ) : (
        <>
          <div style={{ overflowX: 'auto' }}>
            <div className="tc-grid" style={{ display: 'grid', gridTemplateColumns: 'repeat(7, minmax(96px, 1fr))', gap: 6, minWidth: 720 }}>
              {WEEKDAYS.map((w) => (
                <div key={w} style={{ textAlign: 'center', fontSize: 11, fontWeight: 800, letterSpacing: '0.08em', textTransform: 'uppercase', color: 'var(--color-neutral-700)', padding: '2px 0 6px' }}>{w}</div>
              ))}
              {cells.map((d, i) => {
                if (d === null) return <div key={`e${i}`} style={{ background: 'var(--color-neutral-100)', borderRadius: 0, minHeight: 84 }} />
                const dISO = iso(d)
                const dSessions = byDate[dISO] || []
                const isToday = dISO === todayISO
                const hasPractice = dSessions.length > 0
                const open = hasPractice
                  ? () => setDayView(dISO)
                  : (canEdit ? () => setModal({ session: null, date: dISO }) : undefined)
                return (
                  <div key={dISO}
                    onClick={open}
                    // Jakob's Law: a clickable day behaves like a button for keyboard and screen readers
                    {...(open ? {
                      role: 'button', tabIndex: 0, className: 'row-link',
                      'aria-label': `${new Date(dISO + 'T00:00:00').toLocaleDateString('en-GB', { weekday: 'long', month: 'long', day: 'numeric' })}: ${hasPractice ? `${dSessions.length} training session${dSessions.length === 1 ? '' : 's'}, view details` : 'add a training session'}`,
                      onKeyDown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open() } },
                    } : {})}
                    style={{
                      background: hasPractice ? 'var(--color-accent-100)' : '#fff',
                      border: isToday ? '2px solid var(--color-accent)' : (hasPractice ? '1px solid var(--color-accent-200)' : '1px solid var(--color-neutral-300)'),
                      borderRadius: 0, minHeight: 84, padding: '4px 6px',
                      cursor: (hasPractice || canEdit) ? 'pointer' : 'default',
                    }}>
                    <div style={{ fontSize: 12, fontWeight: 800, color: isToday ? 'var(--color-accent)' : NAVY, marginBottom: 4 }}>{d}</div>
                    {hasPractice && (
                      <div style={{ display: 'flex', alignItems: 'center', gap: 4, marginTop: 8 }}>
                        <span style={{ width: 7, height: 7, borderRadius: '50%', background: 'var(--color-accent-800)', flexShrink: 0 }} />
                        <span className="tc-label" style={{ fontSize: 11, fontWeight: 700, color: NAVY }}>
                          {dSessions.length === 1 ? 'Practice' : `${dSessions.length} sessions`}
                        </span>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </div>

          {/* Session list under the grid — full details */}
          {sessions.length === 0 ? (
            <div style={{ marginTop: 14 }}><Empty label="No training sessions scheduled this month" hint={canEdit ? 'Use “Add session”, or click a day, to schedule one.' : 'Use the arrows above to check another month.'} /></div>
          ) : (
            <div style={{ marginTop: 16, overflowX: 'auto' }}>
              <table className="table" style={{ width: '100%', fontSize: 13 }}>
                <thead>
                  <tr>
                    <th style={{ textAlign: 'left' }}>Date</th>
                    <th style={{ textAlign: 'left' }}>Time</th>
                    <th style={{ textAlign: 'left' }}>Team</th>
                    <th style={{ textAlign: 'left' }}>Age</th>
                    <th style={{ textAlign: 'left' }}>Coach</th>
                    <th style={{ textAlign: 'left' }}>Location</th>
                    {canEdit && <th><span className="sr-only">Actions</span></th>}
                  </tr>
                </thead>
                <tbody>
                  {sessions.map((s) => (
                    <tr key={s.id}>
                      <td className="asw-num">{new Date(s.date + 'T00:00:00').toLocaleDateString('en-GB', { weekday: 'short', month: 'short', day: 'numeric' })}</td>
                      <td className="asw-num">{fmtTime(s.start_time)}{s.end_time ? ` – ${fmtTime(s.end_time)}` : ''}</td>
                      <td style={{ fontWeight: 700 }}>{s.group_name || '—'}</td>
                      <td>{s.age_group || '—'}</td>
                      <td>{s.coach_name || '—'}</td>
                      <td>{s.location || '—'}</td>
                      {canEdit && (
                        <td style={{ textAlign: 'right' }}>
                          <button type="button" className="btn" style={{ padding: '2px 10px', fontSize: 12 }} aria-label={`Edit session on ${s.date} at ${fmtTime(s.start_time)}`} onClick={() => setModal({ session: s })}>Edit</button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {dayView && !modal && (
        <DayWidget
          dateISO={dayView}
          sessions={byDate[dayView] || []}
          canEdit={canEdit}
          onClose={() => setDayView(null)}
          onEdit={(s) => { setDayView(null); setModal({ session: s }) }}
          onAdd={() => { const d = dayView; setDayView(null); setModal({ session: null, date: d }) }}
        />
      )}
      {modal && (
        <SessionModal
          session={modal.session || (modal.date ? { date: modal.date } : null)}
          teamId={teamId} academyId={academyId}
          onClose={() => setModal(null)}
          onSaved={(msg) => { setRefresh((r) => r + 1); setNotice(msg || '') }}
        />
      )}
    </div>
  )
}
