import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Trash2, Plus, Pencil } from 'lucide-react'
import { getInductees, createInductee, updateInductee, deleteInductee, getOpenPolls,
  getAwardArchive, createAwardArchive, updateAwardArchive, deleteAwardArchive } from '../api/fame'
import { searchSwimmers } from '../api/swimmers'
import { getCountries } from '../api/core'
import Flag from '../components/Flag'
import { PageHead, notify, Empty, Seg, FilterBar, Skeleton, Modal } from '../components/ui'
import { CropUpload } from '../components/ImageCropper'
import AwardVotes from '../components/admin/AwardVotes'
import { mediaUrl } from '../utils'
import { useAuth } from '../context/AuthContext'
import Pic from '../components/Pic'

const GOLD = 'var(--asw-gold)'
// Postel's Law: search ignores case, accents and punctuation
const fold = (v) => String(v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[-_.'’]/g, ' ').replace(/\s+/g, ' ').trim()

const CATEGORIES = [
  { value: 'LEGEND', label: 'Legends' },
  { value: 'OLYMPIAN', label: 'Olympians' },
  { value: 'ARAB_WINNER', label: 'Arabswim Awards' },
]

// next year down to 2000: a year is always picked first, never typed blind
const YEARS = Array.from({ length: new Date().getFullYear() + 1 - 1999 }, (_, i) => new Date().getFullYear() + 1 - i)
// site-wide age convention: U<n> means n and under; Custom covers anything else
const AGE_CATS = ['Open', 'U18', 'U16', 'U14', 'U12', 'U10']

export default function HallOfFame() {
  const { isAdmin } = useAuth()
  const [inductees, setInductees] = useState([])
  const [picked, setPicked] = useState(null) // null until the visitor chooses a tab
  const [search, setSearch] = useState('')
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [year, setYear] = useState('') // Arabswim Awards: one year at a time
  const [openPolls, setOpenPolls] = useState([])
  const [editing, setEditing] = useState(null)
  const [archive, setArchive] = useState([]) // past Arabswim Awards years (post + PDF)
  const [archiveEdit, setArchiveEdit] = useState(null) // archive post being added/edited
  const loadArchive = () => getAwardArchive().then((r) => setArchive(Array.isArray(r.data) ? r.data : r.data?.results || [])).catch(() => setArchive([]))

  // The whole hall loads once; search then filters in the browser, so results
  // follow every keystroke (Doherty Threshold) with no request per letter
  const load = () => {
    getInductees()
      .then((res) => {
        const d = res.data
        setInductees(Array.isArray(d) ? d : d?.results || [])
        setFailed(false)
      })
      .catch(() => { setInductees([]); setFailed(true) })
      .finally(() => setLoading(false))
  }
  useEffect(load, [])
  useEffect(() => { getOpenPolls().then((r) => setOpenPolls(Array.isArray(r.data) ? r.data : [])).catch(() => {}) }, [])
  useEffect(() => { loadArchive() }, [])

  const q = fold(search)
  const matches = useMemo(
    () => (q ? inductees.filter((p) => fold([p.name, p.country_detail?.name, p.achievements, p.era, p.inducted_year].join(' ')).includes(q)) : inductees),
    [inductees, q]
  )
  const countOf = (cat) => matches.filter((p) => (p.category || 'LEGEND') === cat).length
  // Tesler's Law: open on the first category that has someone in it, and
  // follow the search to wherever the match is, unless the visitor chose a tab
  const firstFilled = CATEGORIES.find((c) => countOf(c.value) > 0)?.value || 'LEGEND'
  const category = picked && (!q || countOf(picked) > 0) ? picked : firstFilled
  const setCategory = setPicked
  // Hick's Law: a visitor is not offered a category nobody is in yet (an open
  // vote keeps the Awards tab). Admins see all three, to fill them.
  const shownCategories = CATEGORIES.filter((c) => isAdmin || loading || c.value === category
    || inductees.some((p) => (p.category || 'LEGEND') === c.value)
    || (c.value === 'ARAB_WINNER' && (openPolls.length > 0 || archive.length > 0)))

  const isAwards = category === 'ARAB_WINNER'
  const inCategory = useMemo(() => matches.filter((p) => (p.category || 'LEGEND') === category), [matches, category])
  // the years that have an award, newest first — winners AND past-year posts
  const years = useMemo(() => {
    const ys = new Set(inCategory.map((p) => p.inducted_year).filter(Boolean))
    if (isAwards) archive.forEach((a) => a.year && ys.add(a.year))
    return [...ys].sort((a, b) => b - a)
  }, [inCategory, archive, isAwards])
  const activeYear = isAwards && years.includes(Number(year)) ? Number(year) : null
  const sorted = useMemo(
    () => inCategory
      .filter((p) => !activeYear || p.inducted_year === activeYear)
      // awards read newest year first; the other halls keep their set order
      .sort((a, b) => (isAwards ? (b.inducted_year || 0) - (a.inducted_year || 0) : 0)
        || (a.display_order ?? 999) - (b.display_order ?? 999) || String(a.name).localeCompare(String(b.name))),
    [inCategory, activeYear, isAwards]
  )

  const archiveShown = useMemo(
    () => (isAwards ? archive : [])
      .filter((a) => !activeYear || a.year === activeYear)
      .sort((a, b) => (b.year || 0) - (a.year || 0) || (a.display_order ?? 999) - (b.display_order ?? 999)),
    [archive, isAwards, activeYear]
  )

  const handleDeleteArchive = async (a) => {
    if (!window.confirm(`Delete the ${a.year} post "${a.title}"?`)) return
    try { await deleteAwardArchive(a.id); loadArchive() } catch { notify('Could not delete the post') }
  }

  const handleDelete = async (p) => {
    if (!window.confirm(`Remove "${p.name}" from the Hall of Fame?`)) return
    try {
      await deleteInductee(p.id)
      setInductees((prev) => prev.filter((x) => x.id !== p.id))
    } catch {
      notify('Failed to remove inductee')
    }
  }

  return (
    <div className="ap-list">
      <PageHead
        title="Hall of Fame"
        sub="The swimmers who defined Arab swimming."
      />

      {/* Common Region: category and search narrow the same list, so they
          share one bar. Each category shows how many it holds, so nobody
          opens an empty one to find out. */}
      <FilterBar count={loading ? null : sorted.length} noun={sorted.length === 1 ? 'inductee' : 'inductees'} active={!!q} onClear={() => setSearch('')}>
        <Seg options={shownCategories.map((c) => ({ value: c.value, label: loading ? c.label : `${c.label} (${countOf(c.value)})` }))} value={category} onChange={setCategory} tabs />
        {isAwards && years.length > 1 && (
          <select className="select" aria-label="Year" value={activeYear || ''} onChange={(e) => setYear(e.target.value)} style={{ flex: '0 0 auto', width: 'auto' }}>
            <option value="">All years</option>
            {years.map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        )}
        {(inductees.length > 6 || q) && (
          <input
            className="input"
            type="search"
            aria-label="Search inductees"
            style={{ flex: '1 1 200px', width: 'auto', minWidth: 0, maxWidth: 280 }}
            placeholder="Search by name or country…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        )}
      </FilterBar>

      {/* Von Restorff: an open vote is the one thing that asks for action here */}
      {isAwards && openPolls.map((p) => (
        <div key={p.slug} className="award-open">
          <span><strong>Voting is open:</strong> {p.title} {p.year}</span>
          <Link to={`/vote/${p.slug}`} className="btn btn-primary" style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center', minHeight: 40 }}>Vote now →</Link>
        </div>
      ))}

      {isAdmin && <AddInductee category={category} onAdded={load} />}
      {isAdmin && isAwards && <AwardVotes onAnnounced={load} />}

      {/* Past Arabswim Awards years: admin can add a post (text) + PDF + cover */}
      {isAwards && (isAdmin || archiveShown.length > 0) && (
        <section className="rule-b pad awards-archive">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', marginBottom: 14 }}>
            <div className="kicker" style={{ margin: 0 }}>Past award years</div>
            {isAdmin && (
              <button type="button" className="btn btn-secondary" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
                onClick={() => setArchiveEdit({})}><Plus size={14} /> Add past year (post + PDF)</button>
            )}
          </div>
          {archiveShown.length === 0 ? (
            isAdmin && <p className="text-muted" style={{ fontSize: 13, margin: 0 }}>No past-year posts yet{activeYear ? ' for this year' : ''}. Add one with a write-up and the results PDF.</p>
          ) : (
            <div style={{ display: 'grid', gap: 20 }}>
              {archiveShown.map((a) => (
                <article key={a.id} className="archive-post" style={{ display: 'grid', gridTemplateColumns: a.cover_url ? '220px 1fr' : '1fr', gap: 20, alignItems: 'start', background: '#fff', border: '1px solid var(--color-divider)', borderTop: `3px solid ${GOLD}`, padding: 18 }}>
                  {a.cover_url && (
                    <div style={{ aspectRatio: '4 / 3', overflow: 'hidden', background: 'var(--color-neutral-200)' }}>
                      <img src={mediaUrl(a.cover_url)} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />
                    </div>
                  )}
                  <div style={{ minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8, flexWrap: 'wrap' }}>
                      <span className="tag tag-dark">{a.year}</span>
                      <h2 style={{ margin: 0, fontSize: 20, letterSpacing: '-0.02em' }}>{a.title}</h2>
                    </div>
                    {a.body && <p style={{ fontSize: 14, lineHeight: 1.7, color: 'var(--color-neutral-800)', margin: '0 0 12px', whiteSpace: 'pre-line' }}>{a.body}</p>}
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0 12px', flexWrap: 'wrap' }}>
                      {a.pdf_url && (
                        <a href={mediaUrl(a.pdf_url)} target="_blank" rel="noreferrer" className="btn btn-primary" style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center', minHeight: 40 }}>View PDF →</a>
                      )}
                      <span style={{ flex: 1 }} />
                      {isAdmin && <button type="button" className="btn btn-ghost" style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }} onClick={() => setArchiveEdit(a)}><Pencil size={13} /> Edit</button>}
                      {isAdmin && <button type="button" className="btn btn-ghost" style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }} onClick={() => handleDeleteArchive(a)}><Trash2 size={13} /> Delete</button>}
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {loading ? (
        <div className="pad"><Skeleton rows={3} height={90} /></div>
      ) : sorted.length === 0 ? (
        failed ? (
          <Empty label="Could not load the Hall of Fame" hint="Check your connection and reload the page." />
        ) : (isAwards && archiveShown.length > 0) ? null : (
          <Empty
            label={q ? 'No inductee matches your search' : `No ${CATEGORIES.find((c) => c.value === category)?.label.toLowerCase()} yet`}
            hint={q ? 'Check the spelling or clear the search.' : 'Inductees are added by the Arab Swim team. The other categories show who is already in.'}
          >
            {q && <button type="button" className="btn btn-secondary" onClick={() => setSearch('')}>Clear search</button>}
          </Empty>
        )
      ) : (
        <div className="grid-2 pad" style={{ display: 'grid', gridTemplateColumns: sorted.length === 1 ? 'minmax(0, 640px)' : '1fr 1fr', gap: 32 }}>
          {sorted.map((p) => {
            const photo = p.photo || p.swimmer_detail?.photo
            return (
              <article key={p.id} className="hair-b" style={{ paddingBottom: 28, borderLeft: `2px solid ${GOLD}`, paddingLeft: 18, display: 'flex', alignItems: 'flex-start', gap: 18 }}>
                {/* the portrait's own 4:5 shape, shown whole beside the text — never stretched into a wide banner.
                    No photo yet -> initials block, same footprint, so photo and no-photo cards line up */}
                <div style={{ width: 'clamp(96px, 28vw, 168px)', aspectRatio: '4 / 5', flex: 'none', overflow: 'hidden', background: photo ? 'var(--asw-portrait-bg)' : 'var(--color-accent-800)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  {photo ? (
                    <Pic kind="person" w={320} src={photo} alt={p.name} />
                  ) : (
                    <span aria-hidden="true" style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 30, color: '#fff', letterSpacing: '0.02em' }}>
                      {p.name.split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase()}
                    </span>
                  )}
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 8, flexWrap: 'wrap' }}>
                  {/* award winners read "<year> Winner"; legends and olympians keep "Class of" */}
                  {p.inducted_year && <span className="tag tag-dark">{isAwards ? `${p.inducted_year} Winner` : `Class of ${p.inducted_year}`}</span>}
                  {/* a decade reads "2010s", not "2010S" */}
                  {p.era && <span className="micro" style={{ textTransform: 'none' }}>{p.era}</span>}
                </div>
                <h2 style={{ margin: '0 0 8px', letterSpacing: '-0.02em' }}>
                  {p.swimmer ? <Link to={`/swimmers/${p.swimmer}`} style={{ color: 'inherit', textDecoration: 'none' }}>{p.name}</Link> : p.name}
                </h2>
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 12, fontSize: 13, color: 'var(--color-neutral-700)' }}>
                  <Flag code={p.country_detail?.code} name={p.country_detail?.name} />
                  <span>{p.country_detail?.name}</span>
                </div>
                {p.achievements && (
                  <p style={{ fontSize: 14, lineHeight: 1.6, color: 'var(--color-neutral-800)', margin: 0 }}>
                    {p.achievements}
                  </p>
                )}
                {(p.swimmer || isAdmin) && (
                /* the link has a row to itself; the admin actions sit on their own row under it */
                <div style={{ display: 'flex', alignItems: 'center', gap: '0 12px', flexWrap: 'wrap', marginTop: 14, paddingTop: 10, borderTop: '1px solid var(--color-divider)' }}>
                  {p.swimmer && (
                    <Link to={`/swimmers/${p.swimmer}`} style={{ fontSize: 13, fontWeight: 600, textDecoration: 'none', display: 'inline-flex', alignItems: 'center', minHeight: 40, flex: isAdmin ? '1 1 100%' : undefined }}>
                      Results, records and medals →
                    </Link>
                  )}
                  <span style={{ flex: 1 }} />
                  {isAdmin && (
                    <button type="button" className="btn btn-ghost" style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }} onClick={() => setEditing(p)}>
                      <Pencil size={13} /> Edit
                    </button>
                  )}
                  {isAdmin && (
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}
                      onClick={() => handleDelete(p)}
                    >
                      <Trash2 size={13} /> Remove
                    </button>
                  )}
                </div>
                )}
                </div>
              </article>
            )
          })}
        </div>
      )}
      {editing && <EditInductee inductee={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load() }} />}
      {archiveEdit && <ArchivePostModal post={archiveEdit} defaultYear={activeYear} onClose={() => setArchiveEdit(null)} onSaved={() => { setArchiveEdit(null); loadArchive(); load() }} />}
    </div>
  )
}

function ArchivePostModal({ post, defaultYear, onClose, onSaved }) {
  const isEdit = !!post.id
  const [f, setF] = useState({
    // the year starts empty on a new post: it is always picked first, deliberately
    year: String(post.year || defaultYear || ''),
    title: post.title || '', body: post.body || '',
  })
  const [pdf, setPdf] = useState(null)
  const [cover, setCover] = useState(null)
  // winners of that year: rows of age category (preset or custom) + several swimmers
  const [winners, setWinners] = useState([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const setRow = (i, patch) => setWinners((w) => w.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  const save = async (e) => {
    e.preventDefault()
    if (!f.title.trim() || !f.year || saving) return
    setSaving(true); setError('')
    try {
      const fd = new FormData()
      fd.append('year', f.year)
      fd.append('title', f.title.trim())
      fd.append('body', f.body)
      if (pdf) fd.append('pdf', pdf)
      if (cover) fd.append('cover', cover)
      if (isEdit) await updateAwardArchive(post.id, fd)
      else await createAwardArchive(fd)
      // every picked winner becomes an Arabswim Awards inductee of that year,
      // so the winners grid under the post fills itself
      let failed = 0
      for (const row of winners) {
        const label = (row.cat === 'CUSTOM' ? row.custom.trim() : row.cat) || ''
        for (const s of row.swimmers) {
          try {
            await createInductee({
              swimmer: s.id, name: s.name, country: s.nationality, category: 'ARAB_WINNER',
              inducted_year: f.year, achievements: label,
            })
          } catch { failed += 1 }
        }
      }
      if (failed) notify(`${failed} winner${failed === 1 ? '' : 's'} could not be added`, 'error')
      onSaved()
    } catch (e2) {
      setError(e2.response?.data?.error || Object.values(e2.response?.data || {}).flat().join(' ') || 'Could not save the post.')
    } finally { setSaving(false) }
  }
  return (
    <Modal title={isEdit ? `Edit ${post.year} award post` : 'Add a past award year'} onClose={onClose} width={520}>
      <form onSubmit={save} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'grid', gridTemplateColumns: '130px 1fr', gap: 12 }}>
          <label className="awv-field"><span>Year</span>
            <select className="select" value={f.year} onChange={(e) => setF({ ...f, year: e.target.value })}>
              <option value="">Year first…</option>
              {YEARS.map((y) => <option key={y} value={String(y)}>{y}</option>)}
            </select></label>
          <label className="awv-field"><span>Title</span>
            <input className="input" autoFocus value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="e.g. Arabswim Awards 2022" /></label>
        </div>
        <label className="awv-field"><span>Post (the write-up)</span>
          <textarea className="input" rows={5} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} style={{ resize: 'vertical', lineHeight: 1.6 }} /></label>
        <label className="awv-field"><span>PDF (results / programme){isEdit && post.pdf_url ? ' — a new file replaces the current one' : ''}</span>
          <input type="file" accept="application/pdf,.pdf" onChange={(e) => setPdf(e.target.files?.[0] || null)} /></label>
        {isEdit && post.pdf_url && !pdf && <a href={mediaUrl(post.pdf_url)} target="_blank" rel="noreferrer" style={{ fontSize: 13 }}>Current PDF →</a>}
        <div className="awv-field"><span>Cover image (optional)</span>
          <CropUpload key={post.id || 'new'} kind="cover" current={post.cover_url} onChange={setCover} /></div>
        <div className="awv-field">
          <span>Winners of {f.year || 'that year'} — each is added to the Awards hall</span>
          {winners.map((row, i) => (
            <div key={i} style={{ display: 'flex', gap: 8, alignItems: 'flex-start', flexWrap: 'wrap', border: '1px solid var(--color-divider)', padding: 10, marginBottom: 8 }}>
              <select className="select" aria-label="Age category" value={row.cat} style={{ flex: '0 0 130px' }}
                onChange={(e) => setRow(i, { cat: e.target.value })}>
                {AGE_CATS.map((c) => <option key={c} value={c}>{c}</option>)}
                <option value="CUSTOM">Custom…</option>
              </select>
              {row.cat === 'CUSTOM' && (
                <input className="input" aria-label="Custom category" placeholder="Category, e.g. Best Coach"
                  value={row.custom} onChange={(e) => setRow(i, { custom: e.target.value })} style={{ flex: '1 1 160px', minWidth: 0 }} />
              )}
              <SwimmerMultiPick picked={row.swimmers} onChange={(list) => setRow(i, { swimmers: list })} />
              <button type="button" className="btn btn-ghost" aria-label="Remove this category row"
                onClick={() => setWinners((w) => w.filter((_, j) => j !== i))}><Trash2 size={13} /></button>
            </div>
          ))}
          <button type="button" className="btn btn-secondary" style={{ display: 'inline-flex', alignItems: 'center', gap: 6, alignSelf: 'flex-start' }}
            onClick={() => setWinners((w) => [...w, { cat: 'Open', custom: '', swimmers: [] }])}>
            <Plus size={14} /> Add a category of winners
          </button>
        </div>
        {error && <div role="alert" style={{ fontSize: 13, color: 'var(--asw-slow)' }}>{error}</div>}
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={!f.title.trim() || !f.year || saving}>{saving ? 'Saving…' : isEdit ? 'Save changes' : 'Add post'}</button>
        </div>
      </form>
    </Modal>
  )
}

// Admin-only: change the year, the text and the photo of someone already in the hall.
function EditInductee({ inductee, onClose, onSaved }) {
  const [name, setName] = useState(inductee.name || '')
  const [year, setYear] = useState(inductee.inducted_year || '')
  const [era, setEra] = useState(inductee.era || '')
  const [achievements, setAchievements] = useState(inductee.achievements || '')
  const [photo, setPhoto] = useState(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const save = async (e) => {
    e.preventDefault()
    if (saving) return
    setSaving(true); setError('')
    try {
      const fd = new FormData()
      if (name.trim()) fd.append('name', name.trim())
      fd.append('inducted_year', year || '')
      fd.append('era', era.trim())
      fd.append('achievements', achievements.trim())
      if (photo) fd.append('photo', photo)
      await updateInductee(inductee.id, fd)
      onSaved()
    } catch {
      setError('Could not save. Check the year and try again.')
    } finally { setSaving(false) }
  }
  const lbl = { display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12, fontWeight: 700, color: 'var(--color-neutral-700)' }
  return (
    <Modal title={`Edit ${inductee.name}`} onClose={onClose} width={480}>
      <form onSubmit={save} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <label style={lbl}><span>Name</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} /></label>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
          <label style={lbl}><span>Year</span>
            <input className="input" type="number" inputMode="numeric" value={year} onChange={(e) => setYear(e.target.value)} /></label>
          <label style={lbl}><span>Era (optional)</span>
            <input className="input" placeholder="e.g. 1990s" value={era} onChange={(e) => setEra(e.target.value)} /></label>
        </div>
        <label style={lbl}><span>Award or achievements</span>
          <textarea className="input" rows={3} style={{ height: 'auto', padding: '8px 12px' }} value={achievements} onChange={(e) => setAchievements(e.target.value)} /></label>
        <div style={lbl}><span>Photo</span>
          <CropUpload kind="person" current={inductee.photo || inductee.swimmer_detail?.photo} onChange={setPhoto} /></div>
        {error && <div role="alert" style={{ fontSize: 13, color: 'var(--asw-slow)' }}>{error}</div>}
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
        </div>
      </form>
    </Modal>
  )
}

/* Admin: one news-style form — fill out who they are and their story, and the
   card appears in the hall, exactly like composing a news post. A database
   swimmer link is optional: legends often predate the results database. */
function AddInductee({ category, onAdded }) {
  const [open, setOpen] = useState(false)
  const catLabel = CATEGORIES.find((c) => c.value === category)?.label
  return (
    <div className="rule-b" style={{ padding: '12px 32px', display: 'flex', justifyContent: 'flex-end' }}>
      <button type="button" className="btn btn-primary" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }} onClick={() => setOpen(true)}>
        <Plus size={14} /> Add to {catLabel}
      </button>
      {open && (
        <InducteeForm category={category} onClose={() => setOpen(false)}
          onSaved={() => { setOpen(false); onAdded(); notify(`Added to ${catLabel}`, 'success') }} />
      )}
    </div>
  )
}

function InducteeForm({ category, onClose, onSaved }) {
  const catLabel = CATEGORIES.find((c) => c.value === category)?.label
  const isAwards = category === 'ARAB_WINNER'
  const [f, setF] = useState({ year: '', name: '', country: '', era: '', story: '' })
  // awards: an age category (preset or custom) and several winners picked at once
  const [cat, setCat] = useState('Open')
  const [custom, setCustom] = useState('')
  const [winners, setWinnersList] = useState([])
  const [photo, setPhoto] = useState(null)
  const [countries, setCountries] = useState([])
  const [query, setQuery] = useState('')
  const [results, setResults] = useState([])
  const [linked, setLinked] = useState(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    getCountries()
      .then((r) => setCountries((Array.isArray(r.data) ? r.data : r.data?.results || [])
        .sort((a, b) => String(a.name).localeCompare(String(b.name)))))
      .catch(() => {})
  }, [])
  useEffect(() => {
    if (!query.trim()) { setResults([]); return }
    const t = setTimeout(() => {
      searchSwimmers(query.trim())
        .then((r) => setResults(Array.isArray(r.data) ? r.data : []))
        .catch(() => setResults([]))
    }, 300)
    return () => clearTimeout(t)
  }, [query])

  // picking a swimmer fills the empty fields but never overwrites typed ones
  const pick = (s) => {
    setLinked(s); setResults([]); setQuery('')
    setF((prev) => ({ ...prev, name: prev.name || s.name, country: prev.country || String(s.nationality || '') }))
  }
  // an Awards entry is always existing database swimmers, picked, never typed;
  // legends and olympians may be written in free text (they can predate the database)
  const catLabelText = cat === 'CUSTOM' ? custom.trim() : cat
  const ready = isAwards
    ? (f.year && winners.length > 0 && catLabelText)
    : (f.name.trim() && f.country)
  const save = async (e) => {
    e.preventDefault()
    if (!ready || saving) return
    setSaving(true); setError('')
    try {
      if (isAwards) {
        // one winner card per picked swimmer, all under the same year and category
        for (const s of winners) {
          await createInductee({
            swimmer: s.id, name: s.name, country: s.nationality, category,
            inducted_year: f.year, achievements: catLabelText,
          })
        }
      } else {
        await createInductee({
          name: f.name.trim(), country: f.country, category,
          era: f.era.trim(), achievements: f.story.trim(),
          ...(linked ? { swimmer: linked.id } : {}),
          ...(f.year ? { inducted_year: f.year } : {}),
          ...(photo ? { photo } : {}),
        })
      }
      onSaved()
    } catch (e2) {
      setError(Object.values(e2.response?.data || {}).flat().join(' ') || 'Could not save. Check the fields and try again.')
    } finally { setSaving(false) }
  }

  return (
    <Modal title={`Add to ${catLabel}`} onClose={onClose} width={560}>
      <form onSubmit={save} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {/* Jakob's Law: same compose flow as a news post — year first, then who, then the story */}
        <div style={{ display: 'grid', gridTemplateColumns: '130px 1fr', gap: 12 }}>
          <label className="awv-field"><span>{isAwards ? 'Award year' : 'Year (Class of…)'}</span>
            <select className="select" value={f.year} onChange={(e) => setF({ ...f, year: e.target.value })}>
              <option value="">{isAwards ? 'Year first…' : 'No year'}</option>
              {YEARS.map((y) => <option key={y} value={y}>{y}</option>)}
            </select></label>
          {isAwards ? (
            <div className="awv-field">
              <span>Age category *</span>
              <div style={{ display: 'flex', gap: 8 }}>
                <select className="select" value={cat} onChange={(e) => setCat(e.target.value)} style={{ flex: cat === 'CUSTOM' ? '0 0 130px' : 1 }}>
                  {AGE_CATS.map((c) => <option key={c} value={c}>{c}</option>)}
                  <option value="CUSTOM">Custom…</option>
                </select>
                {cat === 'CUSTOM' && (
                  <input className="input" aria-label="Custom category" placeholder="Category, e.g. Best Coach"
                    value={custom} onChange={(e) => setCustom(e.target.value)} style={{ flex: 1, minWidth: 0 }} />
                )}
              </div>
            </div>
          ) : (
            <label className="awv-field"><span>Name</span>
              <input className="input" autoFocus value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Given name SURNAME" /></label>
          )}
        </div>
        {isAwards && (
          <div className="awv-field">
            <span>Winners — pick from existing swimmers *</span>
            <SwimmerMultiPick picked={winners} onChange={setWinnersList} />
          </div>
        )}
        {!isAwards && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
          <label className="awv-field"><span>Country</span>
            <select className="select" value={f.country} onChange={(e) => setF({ ...f, country: e.target.value })}>
              <option value="">Choose a country…</option>
              {countries.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select></label>
          <label className="awv-field"><span>Era (optional)</span>
            <input className="input" value={f.era} onChange={(e) => setF({ ...f, era: e.target.value })} placeholder="e.g. 1990s" /></label>
        </div>
        )}
        {!isAwards && (
        <label className="awv-field"><span>Their story (shown on the card)</span>
          <textarea className="input" rows={5} value={f.story} onChange={(e) => setF({ ...f, story: e.target.value })}
            placeholder="Career, titles, records — why they belong in the hall."
            style={{ resize: 'vertical', lineHeight: 1.6 }} /></label>
        )}
        {!isAwards && (
        <div className="awv-field"><span>Photo (optional — a linked swimmer’s profile photo is used otherwise)</span>
          <CropUpload kind="person" onChange={setPhoto} /></div>
        )}
        {!isAwards && (
        <div className="awv-field" style={{ position: 'relative' }}>
          <span>Link a swimmer profile (optional — adds the “Results, records and medals” button)</span>
          {linked ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, border: '1px solid var(--color-divider)', padding: '6px 10px' }}>
              <Flag code={linked.nationality_detail?.code} name={linked.nationality_detail?.name} />
              <span style={{ fontSize: 14, fontWeight: 600 }}>{linked.name}</span>
              <button type="button" className="btn btn-ghost" style={{ marginLeft: 'auto' }} onClick={() => setLinked(null)}>Unlink</button>
            </div>
          ) : (
            <input className="input" type="search" placeholder="Search the database…" value={query} onChange={(e) => setQuery(e.target.value)} />
          )}
          {results.length > 0 && !linked && (
            <div style={{ position: 'absolute', top: '100%', left: 0, right: 0, zIndex: 20, background: 'var(--color-surface, #fff)', border: '1px solid var(--color-divider)', maxHeight: 240, overflowY: 'auto' }}>
              {results.map((s) => (
                <button type="button" key={s.id} onClick={() => pick(s)}
                  style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 12px', cursor: 'pointer', fontSize: 14, width: '100%', minHeight: 36, border: 0, background: 'transparent', color: 'inherit', font: 'inherit', textAlign: 'left' }}>
                  <Flag code={s.nationality_detail?.code} name={s.nationality_detail?.name} />
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{s.name}</span>
                </button>
              ))}
            </div>
          )}
        </div>
        )}
        {error && <div role="alert" style={{ fontSize: 13, color: 'var(--asw-slow)' }}>{error}</div>}
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={!ready || saving}>
            {saving ? 'Saving…' : `Add to ${catLabel}`}
          </button>
        </div>
      </form>
    </Modal>
  )
}

/* Several swimmers for one category: search, pick, picked ones sit as removable chips. */
function SwimmerMultiPick({ picked, onChange }) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState([])
  useEffect(() => {
    if (!q.trim()) { setResults([]); return }
    const t = setTimeout(() => {
      searchSwimmers(q.trim())
        .then((r) => setResults(Array.isArray(r.data) ? r.data : []))
        .catch(() => setResults([]))
    }, 300)
    return () => clearTimeout(t)
  }, [q])
  const add = (s) => {
    if (!picked.some((p) => p.id === s.id)) onChange([...picked, s])
    setQ(''); setResults([])
  }
  return (
    <div style={{ position: 'relative', flex: '1 1 200px', minWidth: 0 }}>
      {picked.length > 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 6 }}>
          {picked.map((s) => (
            <span key={s.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13, fontWeight: 600, border: '1px solid var(--color-divider)', padding: '3px 8px' }}>
              {s.name}
              <button type="button" aria-label={`Remove ${s.name}`} onClick={() => onChange(picked.filter((p) => p.id !== s.id))}
                style={{ border: 0, background: 'transparent', cursor: 'pointer', padding: 0, lineHeight: 1, font: 'inherit' }}>×</button>
            </span>
          ))}
        </div>
      )}
      <input className="input" type="search" aria-label="Search swimmers to add as winners"
        placeholder="Add winners — search swimmers…" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: '100%' }} />
      {results.length > 0 && (
        <div style={{ position: 'absolute', top: '100%', left: 0, right: 0, zIndex: 20, background: 'var(--color-surface, #fff)', border: '1px solid var(--color-divider)', maxHeight: 240, overflowY: 'auto' }}>
          {results.map((s) => (
            <button type="button" key={s.id} onClick={() => add(s)}
              style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 12px', cursor: 'pointer', fontSize: 14, width: '100%', minHeight: 36, border: 0, background: 'transparent', color: 'inherit', font: 'inherit', textAlign: 'left' }}>
              <Flag code={s.nationality_detail?.code} name={s.nationality_detail?.name} />
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{s.name}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
