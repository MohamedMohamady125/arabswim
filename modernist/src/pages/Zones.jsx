import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { getZones, getZone, createZone, updateZone, deleteZone } from '../api/zones'
import { getCountries } from '../api/core'
import { getTeams } from '../api/teams'
import Flag from '../components/Flag'
import { PageHead, Loading, Empty, Modal, FilterBar } from '../components/ui'
import { CropUpload } from '../components/ImageCropper'
import { useAuth } from '../context/AuthContext'
import { nameInitials } from '../utils'
import Pic from '../components/Pic'

const list = (d) => (Array.isArray(d) ? d : d?.results || [])
const fold = (v) => String(v || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[-_.'’]/g, ' ').replace(/\s+/g, ' ').trim()

function acronym(name) {
  if (/[؀-ۿ]/.test(String(name || ''))) return nameInitials(name)
  const words = String(name || '').split(/\s+/).filter(Boolean)
  if (words.length === 1) return words[0].slice(0, 3).toUpperCase()
  return words.slice(0, 3).map((w) => w[0]).join('').toUpperCase()
}

function ZoneLogo({ logo, name, size = 52 }) {
  return (
    <span style={{
      width: size, height: size, borderRadius: '50%', flexShrink: 0, overflow: 'hidden',
      background: logo ? 'var(--color-surface)' : 'var(--color-accent-100)', border: '1px solid var(--color-neutral-300)',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <Pic kind="logo" round w={96} src={logo} fallback={<span className="ap-initials-fill" style={{ fontSize: 16 }}>{acronym(name) || '?'}</span>} />
    </span>
  )
}

function Fld({ label, children }) {
  return (
    <label style={{ display: 'block', marginBottom: 12 }}>
      <div className="kicker" style={{ marginBottom: 4 }}>{label}</div>
      {children}
    </label>
  )
}

export function ZoneModal({ zone, countries = [], onClose, onSaved }) {
  const [form, setForm] = useState({
    name: zone?.name || '',
    country: zone?.country || zone?.country_detail?.id || '',
    founded_year: zone?.founded_year || '',
    description: '', phone: '', email: '', website: '', instagram_url: '', address: '',
  })
  const [logo, setLogo] = useState(null)
  const [banner, setBanner] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [clubs, setClubs] = useState([])
  const [clubIds, setClubIds] = useState([])
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const toggleClub = (id) => setClubIds((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]))

  // Editing: pull the full record so description/contacts aren't wiped on save
  useEffect(() => {
    let alive = true
    if (zone?.id) {
      getZone(zone.id).then((res) => {
        if (!alive) return
        const z = res.data
        setForm((f) => ({
          ...f,
          description: z.description || '', phone: z.phone || '', email: z.email || '',
          website: z.website || '', instagram_url: z.instagram_url || '', address: z.address || '',
          founded_year: z.founded_year || '',
        }))
        setClubIds(z.member_club_ids || [])
      }).catch(() => {})
    }
    return () => { alive = false }
  }, [zone?.id])

  // Clubs are country-scoped: load the roster for the chosen country (clubs,
  // not national teams), so the admin ticks the ones that belong to the zone.
  useEffect(() => {
    let alive = true
    if (!form.country) { setClubs([]); return () => { alive = false } }
    getTeams({ country: form.country, ordering: 'name', page_size: 500 })
      .then((res) => {
        if (!alive) return
        setClubs(list(res.data).filter((t) => !t.is_national_team))
      })
      .catch(() => { if (alive) setClubs([]) })
    return () => { alive = false }
  }, [form.country])

  const save = async () => {
    if (!form.name.trim() || !form.country) { setErr('Name and country are required'); return }
    setBusy(true); setErr('')
    try {
      const fd = new FormData()
      for (const [k, v] of Object.entries(form)) fd.append(k, typeof v === 'string' ? v.trim() : v)
      if (logo) fd.append('logo', logo)
      if (banner) fd.append('banner', banner)
      // Always send the membership (empty clears it) so the picker fully drives it
      if (form.country) fd.append('clubs_csv', clubIds.join(','))
      if (zone?.id) await updateZone(zone.id, fd)
      else await createZone(fd)
      onSaved(zone?.id ? 'Zone saved' : 'Zone added')
    } catch (e) {
      const d = e.response?.data
      setErr(d && typeof d === 'object'
        ? Object.entries(d).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${[].concat(v).join(' ')}`).join(' · ')
        : 'Could not save. Check your connection and try again.')
      setBusy(false)
    }
  }

  return (
    <Modal title={zone?.id ? 'Edit zone' : 'Add zone'} onClose={onClose} width={520}>
      <Fld label="Name"><input className="input" style={{ width: '100%' }} value={form.name} onChange={set('name')} /></Fld>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
        <Fld label="Country">
          <select className="select" style={{ width: '100%' }} value={form.country}
            onChange={(e) => { setForm((f) => ({ ...f, country: e.target.value })); setClubIds([]) }}>
            <option value="">Select country</option>
            {countries.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </Fld>
        <Fld label="Founded year"><input className="input" style={{ width: '100%' }} inputMode="numeric" value={form.founded_year} onChange={set('founded_year')} /></Fld>
        <Fld label="Phone"><input className="input" style={{ width: '100%' }} type="tel" value={form.phone} onChange={set('phone')} /></Fld>
        <Fld label="Email"><input className="input" style={{ width: '100%' }} type="email" value={form.email} onChange={set('email')} /></Fld>
        <Fld label="Website"><input className="input" style={{ width: '100%' }} inputMode="url" value={form.website} onChange={set('website')} /></Fld>
        <Fld label="Instagram"><input className="input" style={{ width: '100%' }} placeholder="@handle" value={form.instagram_url} onChange={set('instagram_url')} /></Fld>
      </div>
      <Fld label="Address"><input className="input" style={{ width: '100%' }} value={form.address} onChange={set('address')} /></Fld>
      {form.country && (
        <Fld label={`Clubs in this zone${clubIds.length ? ` · ${clubIds.length} selected` : ''}`}>
          {clubs.length === 0 ? (
            <div style={{ fontSize: 13, color: 'var(--color-neutral-700)' }}>No clubs found for this country.</div>
          ) : (
            <div style={{ maxHeight: 200, overflowY: 'auto', border: '1px solid var(--color-neutral-300)', padding: 10, display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))', gap: 6 }}>
              {clubs.map((c) => (
                <label key={c.id} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, cursor: 'pointer' }}>
                  <input type="checkbox" checked={clubIds.includes(c.id)} onChange={() => toggleClub(c.id)} />
                  <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{c.name}</span>
                </label>
              ))}
            </div>
          )}
        </Fld>
      )}
      <Fld label="Description"><textarea className="input" rows={3} style={{ width: '100%', resize: 'vertical' }} value={form.description} onChange={set('description')} /></Fld>
      <Fld label="Logo"><CropUpload kind="logo" current={zone?.logo} onChange={setLogo} />{logo && <div style={{ fontSize: 12, color: 'var(--asw-fast)', marginTop: 4 }}>Logo ready ✓</div>}</Fld>
      <Fld label="Cover photo"><CropUpload kind="cover" current={zone?.banner} onChange={setBanner} />{banner && <div style={{ fontSize: 12, color: 'var(--asw-fast)', marginTop: 4 }}>Cover ready ✓</div>}</Fld>
      {err && <div role="alert" style={{ color: 'var(--asw-slow)', fontSize: 12, marginTop: 6 }}>{err}</div>}
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginTop: 16 }}>
        {zone?.id ? (
          <button className="btn btn-secondary" disabled={busy} style={{ color: 'var(--asw-slow)' }}
            onClick={async () => {
              if (!window.confirm(`Delete ${zone.name}?`)) return
              setBusy(true); setErr('')
              try { await deleteZone(zone.id); onSaved('Zone deleted') }
              catch { setErr('Could not delete. Try again.'); setBusy(false) }
            }}>Delete</button>
        ) : <span />}
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn btn-secondary" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="btn btn-primary" onClick={save} disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
        </div>
      </div>
    </Modal>
  )
}

export default function Zones() {
  const { isAdmin } = useAuth()
  const [zones, setZones] = useState([])
  const [countries, setCountries] = useState([])
  const [search, setSearch] = useState('')
  const [country, setCountry] = useState('')
  const [loading, setLoading] = useState(true)
  const [modal, setModal] = useState(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [failed, setFailed] = useState(false)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    let alive = true
    getZones({ page_size: 300 })
      .then((res) => { if (alive) { setZones(list(res.data)); setFailed(false) } })
      .catch(() => { if (alive) setFailed(true) })
      .finally(() => alive && setLoading(false))
    getCountries()
      .then((res) => {
        if (!alive) return
        const all = list(res.data)
        const arab = all.filter((c) => c.region === 'ARAB' || c.region === 'GCC')
        const rest = all.filter((c) => c.region !== 'ARAB' && c.region !== 'GCC')
        setCountries([...arab, ...rest])
      })
      .catch(() => {})
    return () => { alive = false }
  }, [reloadKey])

  const filtered = useMemo(() => {
    const q = fold(search)
    return zones.filter((z) => {
      if (q && !fold([z.name, z.country_detail?.name].join(' ')).includes(q)) return false
      if (country && String(z.country) !== String(country)) return false
      return true
    })
  }, [zones, search, country])

  // Hick's Law: only countries that actually have a zone
  const listCountries = useMemo(() => {
    const m = new Map()
    zones.forEach((z) => { if (z.country_detail) m.set(z.country_detail.id, z.country_detail) })
    const arab = (c) => (c.region === 'ARAB' || c.region === 'GCC' ? 0 : 1)
    return [...m.values()].sort((x, y) => arab(x) - arab(y) || x.name.localeCompare(y.name))
  }, [zones])
  const filtersOn = !!(search.trim() || country)
  const clearFilters = () => { setSearch(''); setCountry('') }

  if (loading) return <Loading label="Loading zones" />

  return (
    <div className="ap-list">
      <PageHead title="Zones" />

      <FilterBar count={filtered.length} noun={filtered.length === 1 ? 'zone' : 'zones'} active={filtersOn} onClear={clearFilters}>
        <input className="input" type="search" aria-label="Search zones"
          style={{ flex: '2 1 200px', width: 'auto', minWidth: 0, maxWidth: 320 }}
          placeholder="Search zones…" value={search} onChange={(e) => setSearch(e.target.value)} />
        {(listCountries.length > 1 || country) && (
          <select className="select" aria-label="Filter by country"
            style={{ flex: '1 1 150px', width: 'auto', minWidth: 0, maxWidth: 220 }}
            value={country} onChange={(e) => setCountry(e.target.value)}>
            <option value="">All countries</option>
            {listCountries.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        )}
        {notice && <span role="status" style={{ flex: 'none', fontSize: 12, color: 'var(--asw-fast)' }}>{notice} ✓</span>}
      </FilterBar>

      {filtered.length === 0 ? (
        failed ? (
          <Empty label="Could not load zones" hint="Check your connection and reload the page." />
        ) : (
          <Empty label="No zones found" hint={filtersOn ? 'Check the spelling, or clear the filters to see every zone.' : 'Zones appear here once they are added.'}>
            {filtersOn && <button type="button" className="btn btn-secondary" onClick={clearFilters}>Clear filters</button>}
          </Empty>
        )
      ) : (
        <div className="pad">
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 16 }}>
            {filtered.map((z) => (
              <div key={z.id} style={{ position: 'relative', background: '#fff', border: '1px solid var(--color-neutral-300)', display: 'flex', flexDirection: 'column' }}>
                <Link to={`/zones/${z.id}`} style={{ padding: '16px 16px', display: 'flex', flexDirection: 'column', gap: 12, flex: 1, color: 'inherit', textDecoration: 'none' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 16, paddingRight: isAdmin ? 52 : 0 }}>
                    <ZoneLogo logo={z.logo} name={z.name} />
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ fontWeight: 700, fontSize: 14, color: 'var(--color-accent-800)', lineHeight: 1.3 }}>{z.name}</div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 5, fontSize: 12, color: 'var(--color-neutral-800)' }}>
                        {z.country_detail && <Flag code={z.country_detail.code} name={z.country_detail.name} />}
                        <span>{[z.country_detail?.name, z.founded_year ? `est. ${z.founded_year}` : null].filter(Boolean).join(' · ')}</span>
                      </div>
                    </div>
                  </div>
                  <div style={{ marginTop: 'auto', paddingTop: 10, borderTop: '1px solid var(--color-neutral-200)', fontSize: 13, fontWeight: 700, color: 'var(--color-accent-800)' }}>View zone →</div>
                </Link>
                {isAdmin && <button className="btn btn-secondary" style={{ position: 'absolute', top: 12, right: 12, fontSize: 11 }} onClick={() => setModal({ zone: z })}>Edit</button>}
              </div>
            ))}
          </div>
        </div>
      )}

      {modal && (
        <ZoneModal zone={modal.zone} countries={countries} onClose={() => setModal(null)}
          onSaved={(msg) => { setModal(null); setReloadKey((k) => k + 1); setNotice(msg || ''); setTimeout(() => setNotice(''), 4000) }} />
      )}
    </div>
  )
}
