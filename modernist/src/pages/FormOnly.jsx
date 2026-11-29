import { useEffect, useMemo, useState } from 'react'
import { LogOut } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { getTeam, updateTeam } from '../api/teams'
import { getAcademy, updateAcademy } from '../api/academies'
import { getCountryProfile, updateCountry, getCountries } from '../api/core'
import { getSwimmer, updateSwimmer } from '../api/swimmers'
import { CropUpload } from '../components/ImageCropper'

// A "form only" account never sees the tabs: it lands here, on a single blank
// form of its own entity (the name is shown, everything else is theirs to
// fill), and nothing else in the app is reachable.
const CONFIGS = {
  CLUB: {
    idField: 'team', nameField: 'team_name', multipart: true,
    load: getTeam, save: updateTeam,
    fields: [
      { type: 'logo', key: 'logo', label: 'Logo', cropKind: 'logo' },
      { type: 'cover', key: 'banner', label: 'Cover photo', cropKind: 'cover' },
      { type: 'text', key: 'founded_year', label: 'Founded year' },
      { type: 'textarea', key: 'description', label: 'About' },
      { type: 'text', key: 'phone', label: 'Phone' },
      { type: 'text', key: 'email', label: 'Email' },
      { type: 'text', key: 'website', label: 'Website' },
      { type: 'text', key: 'instagram_url', label: 'Instagram' },
      { type: 'text', key: 'facebook_url', label: 'Facebook' },
      { type: 'text', key: 'address', label: 'Address' },
    ],
  },
  ACADEMY: {
    idField: 'academy', nameField: 'academy_name', multipart: true,
    load: getAcademy, save: updateAcademy,
    fields: [
      { type: 'logo', key: 'logo', label: 'Logo', cropKind: 'logo' },
      { type: 'text', key: 'city', label: 'City' },
      { type: 'textarea', key: 'description', label: 'About' },
      { type: 'text', key: 'phone', label: 'Phone' },
      { type: 'text', key: 'email', label: 'Email' },
      { type: 'text', key: 'website', label: 'Website' },
      { type: 'text', key: 'instagram', label: 'Instagram' },
      { type: 'text', key: 'address', label: 'Address' },
    ],
  },
  FEDERATION: {
    idField: 'country', nameField: 'country_name', multipart: false,
    load: (id) => getCountryProfile(id).then((r) => ({ data: r.data?.country || r.data })),
    save: updateCountry,
    fields: [
      { type: 'text', key: 'federation_tagline', label: 'Tagline' },
      { type: 'text', key: 'federation_phone', label: 'Phone' },
      { type: 'text', key: 'federation_email', label: 'Email' },
      { type: 'text', key: 'federation_website', label: 'Website' },
      { type: 'text', key: 'federation_address', label: 'Address' },
      { type: 'text', key: 'federation_instagram', label: 'Instagram' },
      { type: 'text', key: 'federation_facebook', label: 'Facebook' },
      { type: 'text', key: 'federation_youtube', label: 'YouTube' },
    ],
  },
  ATHLETE: {
    idField: 'swimmer', nameField: 'swimmer_name', multipart: true,
    load: getSwimmer, save: updateSwimmer,
    fields: [
      { type: 'swimmer', key: 'photo', label: 'Photo', cropKind: 'swimmer' },
      { type: 'select', key: 'sex', label: 'Sex', options: [['', '—'], ['M', 'Male'], ['F', 'Female']] },
      { type: 'date', key: 'date_of_birth', label: 'Date of birth' },
      { type: 'country', key: 'nationality', label: 'Nationality' },
    ],
  },
}

function Row({ label, children }) {
  return (
    <label style={{ display: 'block', marginBottom: 14 }}>
      <div className="kicker" style={{ marginBottom: 4 }}>{label}</div>
      {children}
    </label>
  )
}

export default function FormOnly() {
  const { user, logout } = useAuth()
  const cfg = CONFIGS[user?.role]
  const id = cfg ? user[cfg.idField] : null
  const name = cfg ? user[cfg.nameField] : ''

  const [form, setForm] = useState({})
  const [files, setFiles] = useState({})
  const [countries, setCountries] = useState([])
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [err, setErr] = useState('')
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e?.target ? e.target.value : e }))

  const needsCountries = useMemo(() => cfg?.fields.some((f) => f.type === 'country'), [cfg])

  useEffect(() => {
    let alive = true
    if (cfg && id) {
      cfg.load(id).then((r) => {
        if (!alive) return
        const d = r.data || {}
        const init = {}
        cfg.fields.forEach((f) => {
          if (['logo', 'cover', 'swimmer'].includes(f.type)) return
          init[f.key] = d[f.key] != null ? String(d[f.key]) : ''
        })
        setForm(init)
      }).catch(() => {})
    }
    if (needsCountries) getCountries().then((r) => alive && setCountries(Array.isArray(r.data) ? r.data : r.data?.results || [])).catch(() => {})
    return () => { alive = false }
  }, [cfg, id, needsCountries])

  if (!cfg || !id) {
    return (
      <div style={{ maxWidth: 520, margin: '80px auto', padding: 24, textAlign: 'center' }}>
        <p>Your account isn’t linked to anything to fill in yet. Please contact Arab Swim.</p>
        <button className="btn btn-secondary" onClick={logout}>Log out</button>
      </div>
    )
  }

  const save = async () => {
    setBusy(true); setErr(''); setDone(false)
    try {
      let payload
      if (cfg.multipart) {
        payload = new FormData()
        Object.entries(form).forEach(([k, v]) => payload.append(k, typeof v === 'string' ? v.trim() : v))
        Object.entries(files).forEach(([k, v]) => { if (v) payload.append(k, v) })
      } else {
        payload = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, typeof v === 'string' ? v.trim() : v]))
        if ('nationality' in payload) payload.nationality = payload.nationality ? Number(payload.nationality) : null
        if ('date_of_birth' in payload) payload.date_of_birth = payload.date_of_birth || null
      }
      await cfg.save(id, payload)
      setDone(true)
    } catch (e) {
      const d = e.response?.data
      setErr(d && typeof d === 'object'
        ? Object.entries(d).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${[].concat(v).join(' ')}`).join(' · ')
        : 'Could not save. Check your connection and try again.')
    }
    setBusy(false)
  }

  return (
    <div style={{ minHeight: '100vh', background: 'var(--color-neutral-100)' }}>
      <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '14px 20px', borderBottom: '1px solid var(--color-divider)', background: '#fff' }}>
        <strong style={{ color: 'var(--color-accent-800)' }}>Arab Swim</strong>
        <button className="btn btn-secondary" onClick={logout} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13 }}><LogOut size={14} /> Log out</button>
      </header>

      <div style={{ maxWidth: 560, margin: '0 auto', padding: '28px 18px 60px' }}>
        <div className="kicker">Complete your profile</div>
        <h1 style={{ fontSize: 24, fontWeight: 800, color: 'var(--color-accent-800)', margin: '4px 0 2px' }}>{name}</h1>
        <p className="text-muted" style={{ fontSize: 13, marginBottom: 20 }}>Fill in your details below. Your name is set by Arab Swim; everything else is yours to complete.</p>

        <div style={{ background: '#fff', border: '1px solid var(--color-neutral-300)', padding: 20 }}>
          {cfg.fields.map((f) => {
            if (['logo', 'cover', 'swimmer'].includes(f.type)) {
              return (
                <Row key={f.key} label={f.label}>
                  <CropUpload kind={f.cropKind} onChange={(file) => setFiles((p) => ({ ...p, [f.key]: file }))} />
                  {files[f.key] && <div style={{ fontSize: 12, color: 'var(--asw-fast)', marginTop: 4 }}>Ready ✓</div>}
                </Row>
              )
            }
            if (f.type === 'textarea') {
              return <Row key={f.key} label={f.label}><textarea className="input" rows={3} style={{ width: '100%', resize: 'vertical' }} value={form[f.key] || ''} onChange={set(f.key)} /></Row>
            }
            if (f.type === 'select') {
              return (
                <Row key={f.key} label={f.label}>
                  <select className="select" style={{ width: '100%' }} value={form[f.key] || ''} onChange={set(f.key)}>
                    {f.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                </Row>
              )
            }
            if (f.type === 'country') {
              return (
                <Row key={f.key} label={f.label}>
                  <select className="select" style={{ width: '100%' }} value={form[f.key] || ''} onChange={set(f.key)}>
                    <option value="">Select country…</option>
                    {countries.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                </Row>
              )
            }
            return <Row key={f.key} label={f.label}><input className="input" style={{ width: '100%' }} type={f.type === 'date' ? 'date' : 'text'} value={form[f.key] || ''} onChange={set(f.key)} /></Row>
          })}

          {err && <div role="alert" style={{ color: 'var(--asw-slow)', fontSize: 13, marginBottom: 10 }}>{err}</div>}
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <button className="btn btn-primary" onClick={save} disabled={busy} style={{ height: 44 }}>{busy ? 'Saving…' : 'Save'}</button>
            {done && <span role="status" style={{ fontSize: 13, color: 'var(--asw-fast)' }}>Saved ✓</span>}
          </div>
        </div>
      </div>
    </div>
  )
}
