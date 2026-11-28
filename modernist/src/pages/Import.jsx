import { useState, useEffect, useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  uploadFile, matchSwimmers, matchSwimmersBatch, confirmImport, confirmImportBatch, getConfirmJob,
  getDuplicates, mergeSwimmers, getImportHistory,
  getScrapeJobs, startScrape, downloadScrape,
  getSaudiScrapeJobs, startSaudiScrape, downloadSaudiScrape, deleteSaudiScrapeJob,
} from '../api/importer'
import { getCountries } from '../api/core'
import { getZones } from '../api/zones'
import {
  getChampionships, getChampionship, getClassifications, getSubClassifications,
  getResultsBySwimmer, bulkDeleteResults, setMeetProgram, applyTC,
} from '../api/championships'
import { searchSwimmers } from '../api/swimmers'
import { POOL_TYPES, ARAB_COUNTRY_CODES, formatDate } from '../utils'
import EditableResultsTable from '../components/import/EditableResultsTable'
import ManualEntryForm from '../components/import/ManualEntryForm'
import MeetProgramEditor, { LocalProgramEditor } from '../components/MeetProgramEditor'
import DragDropProgramEditor from '../components/DragDropProgramEditor'
import { PageHead, Loading, notify, Empty, Seg, Stepper, ShowMore, Done } from '../components/ui'

const MAX_FILES = 200

const emptyForm = {
  name: '', date: '', end_date: '', pool: 'LCM', country: '',
  location: '', classification: '', sub_classification: '', zone: '',
  gender_display: '', category_gender_map: null,
}

const errorBox = {
  border: '1px solid var(--asw-slow)', color: 'var(--asw-slow)',
  padding: '10px 12px', fontSize: 13, marginBottom: 16,
}

const successBox = {
  border: '1px solid var(--asw-fast)', color: 'var(--asw-fast)',
  padding: '10px 12px', fontSize: 13, marginBottom: 16,
}

const SESSION_LABEL = { HEATS: 'Heats', SEMIS: 'Semifinals', FINALS: 'Finals' }
const GENDER_LABEL = { M: 'Men', F: 'Women', X: 'Mixed' }

// Read-only day-by-day program extracted from the source file's session
// dates. Shown in the review step so the admin can QA it before confirm —
// the backend saves it automatically with the import.
function DetectedProgram({ program, startDate }) {
  const dayNo = (iso) => {
    if (!startDate || !iso) return null
    const d = Math.round((new Date(`${iso}T00:00:00`) - new Date(`${startDate}T00:00:00`)) / 86400000) + 1
    return d >= 1 && d <= 30 ? d : null
  }
  // Rows carry either an absolute session date or (for sources that only
  // print "DAY n" groupings, e.g. AP Race) a bare day number.
  const keyOf = (row) => row.date || `day-${row.day || 0}`
  const byDate = []
  for (const row of program) {
    const last = byDate[byDate.length - 1]
    if (last && last.key === keyOf(row)) last.rows.push(row)
    else byDate.push({ key: keyOf(row), date: row.date, day: row.day || 0, rows: [row] })
  }
  return (
    <div style={{ border: '1px solid var(--color-divider)', background: 'var(--color-surface)', padding: '16px 16px' }}>
      <div className="kicker" style={{ marginBottom: 4 }}>Program detected from file</div>
      <div className="micro" style={{ marginBottom: 12, textTransform: 'none', letterSpacing: 0 }}>
        Session dates and rounds read from the source file — review the quality here. Saved automatically with the import; you can adjust it afterwards on the Done step or the meet page.
      </div>
      {byDate.map((d) => (
        <div key={d.key} style={{ marginBottom: 10 }}>
          <div style={{ fontFamily: 'var(--font-heading)', fontWeight: 700, fontSize: 13, marginBottom: 4 }}>
            {d.date
              ? `${dayNo(d.date) ? `Day ${dayNo(d.date)} · ` : ''}${formatDate(d.date)}`
              : `Day ${d.day}`}
          </div>
          {d.rows.map((r, i) => (
            <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '4px 8px', borderBottom: '1px solid var(--color-divider)', fontSize: 13, background: '#fff' }}>
              <span style={{ fontWeight: 600 }}>{r.event_name}</span>
              <span className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>{GENDER_LABEL[r.gender] || ''}</span>
              {r.session && <span className="tag tag-neutral" style={{ flex: 'none' }}>{SESSION_LABEL[r.session]}</span>}
              {r.age_category && <span className="tag tag-neutral" style={{ flex: 'none' }}>{r.age_category}</span>}
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

// Doherty Threshold + Goal-Gradient: anything the importer is busy with is
// announced in one place; "3 / 12" in the message becomes a progress bar.
function BusyLine({ msg }) {
  const m = /(\d+)\s*\/\s*(\d+)/.exec(msg || '')
  const pct = m && Number(m[2]) > 0 ? Math.min(100, Math.round((Number(m[1]) / Number(m[2])) * 100)) : null
  return (
    <div className="content-busy" role="status" aria-live="polite">
      <div className="loading" style={{ padding: 0, textAlign: 'left', textTransform: 'none', letterSpacing: 0, color: 'var(--color-text)', fontWeight: 600 }}>{msg || 'Working'}</div>
      {pct !== null && (
        <div className="bar" style={{ marginTop: 8 }} role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
          <div style={{ width: `${pct}%` }} />
        </div>
      )}
      <div className="micro" style={{ marginTop: 6, textTransform: 'none', letterSpacing: 0 }}>
        Keep this tab open. Large files and big meets can take a few minutes.
      </div>
    </div>
  )
}

function StatCells({ items }) {
  return (
    <div className="cellgrid" style={{ gridTemplateColumns: `repeat(${items.length}, 1fr)`, border: '1px solid var(--color-divider)', marginBottom: 20 }}>
      {items.map(([n, l], i) => (
        <div key={i} style={{ textAlign: 'center' }}>
          <div className="asw-num" style={{ fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 24, lineHeight: 1 }}>{n}</div>
          <div className="micro" style={{ marginTop: 6 }}>{l}</div>
        </div>
      ))}
    </div>
  )
}

export default function Import() {
  const [searchParams] = useSearchParams()
  // Pre-selected target meet (e.g. arriving from a meet's "Import File" button)
  const presetChampId = searchParams.get('championship') || ''
  // Live-results mode: arriving from a meet's live panel ("Upload session")
  const presetLiveDay = searchParams.get('live_day') || ''
  const [tab, setTab] = useState('file') // 'file' | 'manual' | 'duplicates' | 'history'
  const [namePdfs, setNamePdfs] = useState([]) // companion PDFs for Egyptian name repair
  // When several files are selected, combine them into ONE meet (e.g. one PDF
  // per day of the same championship) instead of one meet per file.
  const [combineFiles, setCombineFiles] = useState(true)
  const [importMethod, setImportMethod] = useState(null) // null, 'pdf', 'excel', 'html', 'special', 'special_excel'
  const [batchResult, setBatchResult] = useState(null) // special-excel batch confirm summary
  const [specialSearch, setSpecialSearch] = useState('') // filter in "Upload Special" match step
  // Doherty Threshold: a big federation meet has 8,000+ swimmers. Drawing a
  // row with a dropdown for each froze the tab, so the list is drawn a page
  // at a time.
  const MATCH_PAGE = 200
  const [matchLimit, setMatchLimit] = useState(MATCH_PAGE)
  const [step, setStep] = useState(0) // 0=method, 1=upload, 2=details+edit, 3=match, 4=done
  const [matchView, setMatchView] = useState('auto') // match step: auto | review | all
  const [loading, setLoading] = useState(false)
  const [loadingMsg, setLoadingMsg] = useState('')
  const [error, setError] = useState('')

  // Each uploaded file becomes one "meet" with its own import session
  const [meets, setMeets] = useState([])
  const [active, setActive] = useState(0)

  // Reference data
  const [countries, setCountries] = useState([])
  const [classifications, setClassifications] = useState([])
  const [subClassifications, setSubClassifications] = useState([])
  const [zones, setZones] = useState([])
  const [existingMeets, setExistingMeets] = useState([])

  const meet = meets[active] || null

  const updateMeet = (idx, patch) =>
    setMeets((prev) => prev.map((m, i) => (i === idx ? { ...m, ...patch } : m)))

  const setChampForm = (patch) =>
    updateMeet(active, { champForm: { ...meet.champForm, ...patch } })

  // Copy the active meet's country + classification to every included meet, so
  // a whole multi-meet file (e.g. one national season) can be filled in once.
  const applyClassificationToAllIncluded = () => {
    const src = meet?.champForm
    if (!src) return
    setMeets((prev) => prev.map((m) =>
      (m.excluded || m.existingChampId) ? m : {
        ...m,
        champForm: {
          ...m.champForm,
          country: src.country,
          classification: src.classification,
          sub_classification: src.sub_classification,
          zone: src.zone,
        },
      }))
  }

  useEffect(() => {
    getCountries().then((res) => setCountries(res.data)).catch(() => {})
    getClassifications().then((res) => setClassifications(res.data)).catch(() => {})
    // Existing meets (incl. future/calendar-only) so files can be imported
    // into a manually created meet instead of always creating a new one
    getChampionships({ page_size: 1000, ordering: '-date', include_calendar_only: 1 })
      .then((res) => setExistingMeets(res.data?.results || res.data || []))
      .catch(() => {})
  }, [])

  const activeClassification = meet?.champForm?.classification
  useEffect(() => {
    if (activeClassification) {
      getSubClassifications(activeClassification).then((res) => setSubClassifications(res.data)).catch(() => {})
    } else {
      setSubClassifications([])
    }
  }, [activeClassification])

  // Regional meets cascade country -> zone. The zone list is scoped to the
  // chosen country (Hick's Law: only that country's zones, never all of them).
  const regionalClassId = classifications.find((c) => c.name?.trim().toLowerCase() === 'regional')?.id
  const isRegional = regionalClassId != null && String(activeClassification) === String(regionalClassId)
  const activeCountry = meet?.champForm?.country
  useEffect(() => {
    if (isRegional && activeCountry) {
      getZones({ country: activeCountry, page_size: 300 })
        .then((res) => setZones(res.data?.results || res.data || []))
        .catch(() => setZones([]))
    } else {
      setZones([])
    }
  }, [isRegional, activeCountry])

  // The file's "Sub-Classification" column fills the picker by itself, once,
  // as soon as the list for the chosen classification has loaded.
  const fileSub = (meet?.preview?.meet?.sub_classification || '').trim().toLowerCase()
  useEffect(() => {
    if (!meet || !fileSub || meet.subPrefilled || meet.champForm.sub_classification) return
    const hit = subClassifications.find((x) =>
      String(x.classification) === String(meet.champForm.classification) && x.name?.trim().toLowerCase() === fileSub)
    if (hit) updateMeet(active, { subPrefilled: true, champForm: { ...meet.champForm, sub_classification: String(hit.id) } })
  }, [subClassifications, active, fileSub, meet?.champForm?.classification])

  const selectMethod = (method) => {
    setImportMethod(method)
    setNamePdfs([])
    // Excel exports are one meet per file; PDFs/HTML are usually one meet split
    // over several daily files, so default to combining those.
    setCombineFiles(method !== 'excel' && method !== 'special_excel')
    setStep(1)
  }

  const handleUpload = async (e) => {
    const files = Array.from(e.target.files || [])
    if (!files.length) return
    if (files.length > MAX_FILES) {
      setError(`You can import at most ${MAX_FILES} files at once — only the first ${MAX_FILES} will be used.`)
      files.length = MAX_FILES
    } else {
      setError('')
    }

    setLoading(true)
    const parsed = []
    const failures = []

    const buildMeetEntry = (fileName, meetData) => {
      const m = meetData.meet
      const inferredCountry = countries.find((c) => c.code === m.inferred_country)
      // Prefill the classification dropdown from the Excel "Classification"
      // column (parsed as a name) by matching it to a known classification id.
      const inferredClass = (classifications || []).find(
        (c) => c.name?.toLowerCase() === (m.classification || '').toLowerCase())
      // Auto-fill start/end dates: parsed meet dates first (any format the
      // file used), then fall back to the detected day-by-day program dates.
      const startDates = _extractDatesForInput(m.date)
      const endDates = _extractDatesForInput(m.date_end)
      const progDates = (meetData.program || []).map((p) => p.date).filter(Boolean).sort()
      const autoStart = startDates[0] || progDates[0] || ''
      const autoEndRaw = endDates[0] || startDates[1] || progDates[progDates.length - 1] || ''
      const autoEnd = autoEndRaw && autoEndRaw !== autoStart ? autoEndRaw : ''
      return {
        fileName,
        importId: meetData.import_id,
        preview: meetData,
        editedPreview: meetData,
        meetWarnings: meetData.meet_warnings || [],
        champForm: {
          ...emptyForm,
          name: m.name || '',
          date: autoStart,
          end_date: autoEnd,
          pool: m.pool || 'LCM',
          country: inferredCountry?.id?.toString() || '',
          location: m.location || '',
          classification: inferredClass?.id?.toString() || '',
        },
        arabOnly: false,
        excluded: false,
        existingChampId: presetChampId,
        programItems: [],
        matches: [], matchStats: {}, decisions: {}, result: null, confirmError: '',
      }
    }

    for (let i = 0; i < files.length; i++) {
      const file = files[i]
      const repairing = namePdfs.length ? ' + repairing names from PDFs' : ''
      setLoadingMsg(files.length > 1 ? `Parsing ${i + 1} / ${files.length}${repairing}: ${file.name}` : `Parsing${repairing}…`)
      try {
        const formData = new FormData()
        formData.append('file', file)
        for (const pdf of namePdfs) formData.append('name_pdfs', pdf)
        const res = await uploadFile(formData)

        if (res.data.meets) {
          // Multi-meet Excel: one file produced multiple meets
          for (const meetData of res.data.meets) {
            const label = res.data.meets.length > 1
              ? `${file.name} — ${meetData.meet.name}`
              : file.name
            parsed.push(buildMeetEntry(label, meetData))
          }
        } else {
          // Single meet
          parsed.push(buildMeetEntry(file.name, res.data))
        }
      } catch (err) {
        failures.push(`${file.name}: ${err.response?.data?.error || 'failed to parse'}`)
      }
    }
    setLoading(false)
    setLoadingMsg('')

    if (!parsed.length) {
      setError(failures.join(' • ') || 'Failed to parse file')
      return
    }
    if (failures.length) {
      setError(`Some files could not be parsed: ${failures.join(' • ')}`)
    }

    // Combine several files into a single meet (e.g. one PDF per day of the
    // same championship). Events with the same name/gender/round are merged;
    // the backend still dedupes identical results on confirm.
    const finalMeets = (combineFiles && parsed.length > 1)
      ? [mergeMeetEntries(parsed)]
      : parsed
    setMeets(finalMeets)
    setActive(0)
    if (importMethod === 'special_excel') {
      // Special Excel: meet details come straight from the file (meets are
      // imported unpublished) — skip the per-meet forms and go straight to
      // the aggregated athlete review.
      await handleMatch(finalMeets)
    } else {
      setStep(2)
    }
  }

  // Fold several single-file meet entries into one. Keeps the first file's meet
  // metadata + import_id (its cached parse is still valid for the confirm call),
  // and stacks every file's events into one combined, editable preview that is
  // sent as `modified_preview`.
  const mergeMeetEntries = (entries) => {
    const base = entries[0]
    const evKey = (ev) => `${ev.event_name}|${ev.gender}|${ev.round_type || ''}`
    const events = []
    const byKey = new Map()
    let latestEnd = base.champForm.end_date || base.champForm.date || ''
    let earliestStart = base.champForm.date || ''
    for (const entry of entries) {
      const p = entry.preview
      if (entry.champForm.date && (!earliestStart || entry.champForm.date < earliestStart)) {
        earliestStart = entry.champForm.date
      }
      const entryEnd = entry.champForm.end_date || entry.champForm.date || ''
      if (entryEnd && entryEnd > latestEnd) latestEnd = entryEnd
      for (const ev of (p.events || [])) {
        const k = evKey(ev)
        if (byKey.has(k)) {
          byKey.get(k).results.push(...(ev.results || []))
        } else {
          const copy = { ...ev, results: [...(ev.results || [])] }
          byKey.set(k, copy)
          events.push(copy)
        }
      }
    }
    const merged = {
      ...base.preview,
      events,
      stats: {
        ...(base.preview.stats || {}),
        total_events: events.length,
        total_results: events.reduce((s, ev) => s + ev.results.length, 0),
      },
    }
    return {
      ...base,
      fileName: `${entries.length} files → 1 meet (${entries.map((e) => e.fileName).join(', ')})`,
      // preview stays as file #1 so it differs from editedPreview → the merged
      // set is sent to the server as modified_preview.
      editedPreview: merged,
      _fullPreview: merged,
      meetWarnings: entries.flatMap((e) => e.meetWarnings || []),
      champForm: {
        ...base.champForm,
        date: earliestStart,
        end_date: latestEnd && latestEnd !== earliestStart ? latestEnd : base.champForm.end_date,
      },
    }
  }

  const toggleArabOnly = (idx) => {
    const m = meets[idx]
    const newVal = !m.arabOnly
    if (newVal) {
      // Filter to Arab swimmers only
      const filtered = {
        ...m.editedPreview,
        events: m.editedPreview.events.map((ev) => ({
          ...ev,
          results: ev.results.filter((r) =>
            ev.is_relay || ARAB_COUNTRY_CODES.has((r.nationality_code || '').toUpperCase())
          ),
        })).filter((ev) => ev.results.length > 0),
      }
      filtered.stats = {
        ...filtered.stats,
        total_results: filtered.events.reduce((s, ev) => s + ev.results.length, 0),
        total_events: filtered.events.length,
      }
      updateMeet(idx, { arabOnly: true, editedPreview: filtered, _fullPreview: m.editedPreview })
    } else {
      // Restore full preview
      updateMeet(idx, { arabOnly: false, editedPreview: m._fullPreview || m.preview })
    }
  }

  const toggleExcluded = (idx) => {
    updateMeet(idx, { excluded: !meets[idx].excluded })
    // If excluding the active meet, jump to the next included one
    if (!meets[idx].excluded) {
      const next = meets.findIndex((m, i) => i !== idx && !m.excluded)
      if (next >= 0) setActive(next)
    }
  }

  const formComplete = (m) => m.excluded || !!m.existingChampId || (m.champForm.name && m.champForm.country && m.champForm.date)
  const missingFields = (m) => {
    const out = []
    if (!m.champForm.name) out.push('name')
    if (!m.champForm.country) out.push('country')
    if (!m.champForm.date) out.push('start date')
    return out
  }
  const allFormsComplete = meets.every(formComplete)
  const includedMeets = meets.filter((m) => !m.excluded)

  // Auto decision per matched athlete.
  // "Upload Special": default EVERYONE to skip — the admin opts athletes
  // in one by one, so leave decisions empty (the backend treats an
  // unlisted swimmer as skip when special=true).
  // Everything else (incl. "Upload Special Excel"): match/create defaults —
  // auto:true lets the backend re-match a "create" at write time. In a
  // multi-meet batch every meet is matched before any is imported, so a
  // shared athlete is tagged "create" in each meet; the backend re-check
  // reuses the profile a sibling meet already created instead of spawning
  // a duplicate. A manual dropdown change drops this flag (see
  // updateDecision) and forces a genuine new swimmer.
  const autoDecisions = (matches) => {
    const auto = {}
    for (const m of matches) {
      if (m.match_type === 'exact' || m.match_type === 'variant' || (m.match_type === 'fuzzy' && m.confidence >= 92)) {
        auto[m.parsed_name] = { action: 'match', swimmer_id: m.matched_swimmer?.id }
      } else {
        auto[m.parsed_name] = { action: 'create', auto: true }
      }
    }
    return auto
  }

  const handleMatch = async (meetsArg) => {
    setLoading(true)
    setError('')
    try {
      // meetsArg is only a meets array when called from handleUpload; from a
      // button onClick it's the click event — spreading that throws and the
      // catch below mislabels it as a server failure.
      const updated = [...(Array.isArray(meetsArg) ? meetsArg : meets)]
      const included = updated.filter((m) => !m.excluded)
      if (specialExcel) {
        // One request matches hundreds of meets — a multi-meet special Excel
        // (e.g. 2,000+ small meets) would otherwise spend most of its time
        // on HTTP round trips.
        const idxById = new Map()
        updated.forEach((m, i) => { if (!m.excluded) idxById.set(m.importId, i) })
        const ids = [...idxById.keys()]
        const CHUNK = 300
        for (let c = 0; c < ids.length; c += CHUNK) {
          const chunk = ids.slice(c, c + CHUNK)
          setLoadingMsg(`Matching swimmers — ${Math.min(c + chunk.length, ids.length)} / ${ids.length} meets…`)
          // A chunk that dies on a transient blip (backend restart/deploy,
          // network hiccup) retries instead of failing the whole step.
          let res
          for (let attempt = 1; ; attempt++) {
            try {
              res = await matchSwimmersBatch(chunk, true)
              break
            } catch (e) {
              if (attempt >= 6) throw e
              setLoadingMsg(`Server busy — retrying (${attempt}/5)…`)
              // Backoff long enough to ride out a backend redeploy (~2 min)
              await new Promise((r) => setTimeout(r, Math.min(8000 * attempt, 40000)))
            }
          }
          if ((res.data.expired || []).length) {
            throw Object.assign(new Error('expired'), {
              response: { data: { error: `${res.data.expired.length} meets expired from the import cache — upload the file again` } },
            })
          }
          for (const [iid, data] of Object.entries(res.data.results || {})) {
            const i = idxById.get(iid)
            if (i === undefined) continue
            updated[i] = { ...updated[i], matches: data.matches, matchStats: data.stats, decisions: autoDecisions(data.matches) }
          }
        }
      } else {
        let done = 0
        for (let i = 0; i < updated.length; i++) {
          if (updated[i].excluded) continue
          done++
          setLoadingMsg(included.length > 1 ? `Matching swimmers ${done} / ${included.length}…` : 'Matching swimmers…')
          // Same retry armor as the batch path: a transient network drop or
          // backend restart must not kill the whole match step.
          let res
          for (let attempt = 1; ; attempt++) {
            try {
              res = await matchSwimmers(updated[i].importId, special)
              break
            } catch (e) {
              if (attempt >= 6) throw e
              setLoadingMsg(`Server busy — retrying (${attempt}/5)…`)
              await new Promise((r) => setTimeout(r, Math.min(8000 * attempt, 40000)))
            }
          }
          const auto = special ? {} : autoDecisions(res.data.matches)
          updated[i] = { ...updated[i], matches: res.data.matches, matchStats: res.data.stats, decisions: auto }
        }
      }
      setMeets(updated)
      setActive(0)
      setStep(3)
    } catch (err) {
      setError(err.response?.data?.error
        || (err.response?.status ? `Failed to match swimmers (HTTP ${err.response.status})` : 'Failed to match swimmers — the server did not respond; try again'))
    } finally {
      setLoading(false)
      setLoadingMsg('')
    }
  }

  const handleConfirm = async () => {
    setLoading(true)
    setError('')

    if (specialExcel) {
      // One background job imports the whole batch (meets created
      // unpublished); the shared decision map applies to every meet.
      try {
        const included = meets.filter((m) => !m.excluded)
        const decisions = {}
        included.forEach((m) => Object.assign(decisions, m.decisions || {}))
        const items = included.map((m) => ({ import_id: m.importId, championship_details: m.champForm }))
        setLoadingMsg(`Starting batch import of ${items.length} meets…`)
        const res = await confirmImportBatch({ items, swimmer_decisions: decisions, special: true, unpublished: true })
        const jobId = res.data.job_id
        let jobData = null
        const MAX_POLLS = 2880 // ~2 hours at 2.5s intervals
        for (let poll = 0; poll < MAX_POLLS; poll++) {
          await new Promise((r) => setTimeout(r, 2500))
          const jr = await getConfirmJob(jobId)
          jobData = jr.data
          if (jobData.status === 'done' || jobData.status === 'failed') break
          setLoadingMsg(jobData.progress || 'Importing…')
        }
        setLoading(false)
        setLoadingMsg('')
        if (jobData?.status === 'done') {
          setBatchResult(jobData.result)
          setStep(4)
        } else if (jobData?.status === 'failed') {
          setError(jobData.error || 'Batch import failed')
        } else {
          setError('Batch import is still running on the server — check the import history later.')
        }
      } catch (err) {
        setLoading(false)
        setLoadingMsg('')
        setError(err.response?.data?.error || 'Failed to start batch import')
      }
      return
    }

    const updated = [...meets]
    const included = updated.filter((m) => !m.excluded)
    let anyOk = false
    let done = 0
    for (let i = 0; i < updated.length; i++) {
      const m = updated[i]
      if (m.excluded) continue
      done++
      setLoadingMsg(included.length > 1 ? `Importing ${done} / ${included.length}: ${m.champForm.name}` : 'Importing…')
      try {
        const payload = {
          import_id: m.importId,
          swimmer_decisions: m.decisions,
          special,
          unpublished: specialExcel,
        }
        if (m.existingChampId) {
          payload.championship_id = Number(m.existingChampId)
        } else {
          payload.championship_details = m.champForm
        }
        if (m.editedPreview && m.editedPreview !== m.preview) {
          payload.modified_preview = m.editedPreview
        }
        if (presetLiveDay) {
          payload.live_day = Number(presetLiveDay)
          payload.live_source = importMethod === 'html' ? 'LINK' : 'PDF'
          payload.live_label = m.fileName || ''
        }
        // Run as a background job on the server — big meets (Egypt:
        // 30k-80k results) take longer than any request timeout allows.
        payload.background = true
        const res = await confirmImport(payload)
        const jobId = res.data.job_id
        let jobData = null
        const MAX_POLLS = 240 // ~10 minutes at 2.5s intervals
        for (let poll = 0; poll < MAX_POLLS; poll++) {
          await new Promise((r) => setTimeout(r, 2500))
          const jr = await getConfirmJob(jobId)
          jobData = jr.data
          if (jobData.status === 'done' || jobData.status === 'failed') break
          const prefix = updated.length > 1 ? `Importing ${i + 1} / ${updated.length}: ` : 'Importing — '
          setLoadingMsg(prefix + (jobData.progress || 'working…'))
        }
        if (jobData && jobData.status !== 'done' && jobData.status !== 'failed') {
          updated[i] = { ...m, confirmError: 'Import timed out — the job may still be running on the server. Refresh the page later.' }
          continue
        }
        if (jobData.status === 'failed') {
          updated[i] = { ...m, confirmError: jobData.error || 'Failed to import' }
          continue
        }
        updated[i] = { ...m, result: jobData.result, confirmError: '' }
        anyOk = true
        // save the program planned in the review step (non-fatal on failure)
        const champId = jobData.result?.championship_id
        if (champId && (m.programItems || []).length > 0) {
          try {
            const byDay = {}
            m.programItems.forEach((it) => { (byDay[it.day] = byDay[it.day] || []).push(it) })
            const items = Object.values(byDay).flatMap((arr) => arr.map((it, j) => ({
              day: it.day, event: it.event, gender: it.gender, order: j,
              session: it.session || '', age_category: it.age_category || '',
            })))
            await setMeetProgram(champId, items)
          } catch { /* program can still be set on the Done step */ }
        }
      } catch (err) {
        updated[i] = { ...m, confirmError: err.response?.data?.error || 'Failed to import' }
      }
    }
    setMeets(updated)
    setLoading(false)
    setLoadingMsg('')
    if (anyOk) {
      setStep(4)
    } else {
      setError(updated.map((m) => m.confirmError).filter(Boolean).join(' • '))
    }
  }

  const updateDecision = (name, action, swimmerId) => {
    updateMeet(active, {
      decisions: { ...meet.decisions, [name]: { action, swimmer_id: swimmerId } },
    })
  }

  // "Upload Special Excel": one athlete may appear in many of the uploaded
  // meets, so a decision (merge/create/skip) must be written to EVERY included
  // meet that lists that athlete. `decision` of null removes it (skip).
  const setAthleteDecision = (name, decision) => {
    setMeets((prev) => prev.map((m) => {
      if (m.excluded) return m
      const has = (m.matches || []).some((x) => (x.parsed_name || x.name_upper) === name)
      if (!has) return m
      const next = { ...(m.decisions || {}) }
      if (decision) next[name] = decision
      else delete next[name]
      return { ...m, decisions: next }
    }))
  }

  // Bulk variant: apply/clear decisions for MANY athletes in one state pass
  // (per-athlete calls would re-map every meet once per athlete — too slow
  // for multi-thousand-row special Excels).
  const setAthleteDecisions = (entries) => {
    setMeets((prev) => prev.map((m) => {
      if (m.excluded) return m
      let changed = false
      const next = { ...(m.decisions || {}) }
      for (const [name, decision] of Object.entries(entries)) {
        if (!(m.matches || []).some((x) => (x.parsed_name || x.name_upper) === name)) continue
        if (decision) { next[name] = decision; changed = true }
        else if (name in next) { delete next[name]; changed = true }
      }
      return changed ? { ...m, decisions: next } : m
    }))
  }

  // "Upload Special": toggle whether a parsed athlete is kept. Checked uses
  // the same match/create decision the normal flow would (so an existing
  // profile is reused); unchecked drops the athlete from the decisions,
  // leaving the backend to skip them.
  const toggleKeep = (m, keep) => {
    const next = { ...meet.decisions }
    if (keep) {
      next[m.parsed_name] = (m.match_type === 'exact' || m.match_type === 'variant' || (m.match_type === 'fuzzy' && m.confidence >= 92))
        ? { action: 'match', swimmer_id: m.matched_swimmer?.id }
        : { action: 'create', auto: true }
    } else {
      delete next[m.parsed_name]
    }
    updateMeet(active, { decisions: next })
  }

  const resetAll = () => {
    setImportMethod(null)
    setStep(0)
    setMeets([])
    setActive(0)
    setSpecialSearch('')
    setError('')
    setBatchResult(null)
  }

  const switchTab = (t) => {
    setTab(t)
    setError('')
  }

  const stepLabels = ['Choose type', 'Upload', 'Review & edit', 'Match swimmers', 'Done']

  const acceptTypes = importMethod === 'pdf' ? '.pdf' : importMethod === 'excel' ? '.xlsx,.xls,.csv' : importMethod === 'html' ? '.html,.htm' : importMethod === 'special_excel' ? '.xlsx,.xls' : '.pdf,.html,.htm,.xlsx,.xls,.csv'
  const allowMultiple = true
  // "Upload Special": import a file but keep ONLY hand-picked athletes.
  const special = importMethod === 'special'
  // "Upload Special Excel": import a swimmer-centric workbook of past swims
  // across many meets; meets are created UNPUBLISHED (profile-only) and the
  // review is per-athlete (merge/create) across every meet at once.
  const specialExcel = importMethod === 'special_excel'

  // Match step: a fuzzy candidate is the only case where the admin's eye adds something
  const needsReview = (m) => m.match_type === 'fuzzy' && !!m.matched_swimmer
  const reviewCount = step === 3 && meets[active]?.matches ? meets[active].matches.filter(needsReview).length : 0
  const effMatchView = matchView === 'auto' ? (reviewCount > 0 ? 'review' : 'all') : (reviewCount > 0 ? matchView : 'all')

  // Tab bar for switching between uploaded meets (steps 2-4)
  const meetTabs = meets.length > 1 && (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 16 }}>
      {meets.map((m, i) => (
        <button
          key={m.importId}
          type="button"
          onClick={() => setActive(i)}
          aria-pressed={i === active}
          className={i === active ? 'btn btn-primary' : 'btn btn-secondary'}
          style={{
            fontSize: 12, padding: '4px 10px',
            ...(m.excluded ? { opacity: 0.4, textDecoration: 'line-through' } : {}),
          }}
        >
          <span className="asw-num">{i + 1}</span>
          <span style={{ maxWidth: 160, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {m.champForm.name || m.fileName}
          </span>
          {step === 2 && m.excluded && (
            <span title="Excluded from import" style={{ color: i === active ? '#fff' : 'var(--asw-slow)' }}>✕</span>
          )}
          {step === 2 && !m.excluded && !formComplete(m) && (
            <span title="Missing required fields" style={{ color: i === active ? '#fff' : 'var(--asw-slow)' }}>●</span>
          )}
          {step === 2 && !m.excluded && formComplete(m) && (
            <span style={{ color: i === active ? '#fff' : 'var(--asw-fast)' }}>✓</span>
          )}
          {step === 4 && (m.result
            ? <span style={{ color: i === active ? '#fff' : 'var(--asw-fast)' }}>✓</span>
            : <span style={{ color: i === active ? '#fff' : 'var(--asw-slow)' }}>✕</span>)}
        </button>
      ))}
    </div>
  )

  return (
    <div>
      <PageHead kicker="Admin" title="Import Results" sub="Upload meet files, review parsed data, match swimmers and import" />

      {presetLiveDay && (
        <div style={{
          margin: '16px 32px 0', padding: '10px 16px', fontSize: 13, fontWeight: 600,
          border: '1px solid var(--asw-slow)', color: 'var(--asw-slow)',
        }}>
          Live session upload — Day {presetLiveDay}. Import into the pre-selected meet; the session will be logged on the live panel.
        </div>
      )}

      {/* Top-level tool switcher */}
      <div className="tabbar rule-b">
        <Seg
          tabs
          options={[
            { value: 'file', label: 'Import file' },
            { value: 'manual', label: 'Manual entry' },
            { value: 'scrape', label: 'Scrape Egypt (ESF)' },
            { value: 'saudi', label: 'Scrape Saudi (SSF)' },
            { value: 'duplicates', label: 'Duplicates' },
            { value: 'history', label: 'History' },
          ]}
          value={tab}
          onChange={switchTab}
        />
      </div>

      {/* Goal-Gradient / Zeigarnik / Uniform Connectedness: the five steps of a
          file import on one connected track, on a row of their own */}
      {tab === 'file' && (
        <div className="rule-b" style={{ padding: '16px 32px 0' }}>
          <div style={{ maxWidth: 760 }}>
            <Stepper steps={stepLabels} current={step === 4 ? stepLabels.length : step} />
          </div>
        </div>
      )}

      <div className="pad">
        {error && <div role="alert" style={errorBox}>{error}</div>}
        {tab === 'file' && loading && step > 0 && step < 4 && <BusyLine msg={loadingMsg} />}

        {tab === 'manual' && <ManualEntryForm onComplete={() => switchTab('manual')} />}
        {tab === 'duplicates' && <DuplicatesTab />}
        {tab === 'history' && <HistoryTab />}
        {tab === 'scrape' && <ScrapeTab />}
        {tab === 'saudi' && <SaudiScrapePanel />}

        {tab === 'file' && (
          <>
            {/* Step 0: Method selection */}
            {step === 0 && (() => {
              const METHODS = [
                { key: 'pdf', kicker: 'PDF', title: 'Results PDF', desc: 'Splash, HY-TEK and FRMN result sheets' },
                { key: 'excel', kicker: 'Excel · CSV', title: 'Excel or CSV', desc: `Spreadsheets of results — up to ${MAX_FILES} files at once` },
                { key: 'html', kicker: 'HTML', title: 'Web page (HTML)', desc: "Saved Nat'2i pages (Tunisia)" },
              ]
              const SPECIAL = [
                { key: 'special', kicker: 'Any file', title: 'Only chosen athletes', desc: 'Any PDF, Excel or HTML file — keep only the athletes you tick' },
                { key: 'special_excel', kicker: 'Excel', title: 'Past swims onto profiles', desc: 'A workbook of old swims across many meets, added to swimmer profiles without publishing the meets' },
              ]
              const tile = (m) => (
                <button key={m.key} type="button" className="content-method" onClick={() => selectMethod(m.key)}>
                  <span className="kicker">{m.kicker}</span>
                  <strong>{m.title}</strong>
                  <span>{m.desc}</span>
                </button>
              )
              return (
                <div>
                  {/* Parkinson's Law: say how long and how many steps before starting */}
                  <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', margin: '0 0 16px', maxWidth: 720 }}>
                    <strong style={{ color: 'var(--color-text)' }}>What kind of file do you have?</strong> Four short steps follow. Nothing is saved to the site until you press Confirm at the end, and you can go back at any point.
                  </p>
                  <div className="content-methods">{METHODS.map(tile)}</div>
                  {/* Hick's Law / Pareto: the two rare import types stay out of the way */}
                  <div style={{ marginTop: 14 }}>
                    <div className="content-methods" style={{ marginBottom: 10 }}>{SPECIAL.map(tile)}</div>
                  </div>
                </div>
              )
            })()}

            {/* Step 1: Upload */}
            {step === 1 && (
              <div style={{ border: '1px solid var(--color-divider)', padding: '48px 32px', textAlign: 'center' }}>
                <div className="kicker" style={{ marginBottom: 8 }}>
                  {importMethod === 'pdf' ? 'PDF' : importMethod === 'html' ? 'HTML' : special ? 'Only chosen athletes' : specialExcel ? 'Past swims onto profiles' : 'Excel / CSV'}
                </div>
                <h3 style={{ marginBottom: 8 }}>
                  {importMethod === 'pdf' ? 'Upload PDF files' : importMethod === 'html' ? 'Upload HTML files' : special ? 'Upload the results files' : specialExcel ? 'Upload the Excel workbook' : 'Upload Excel or CSV files'}
                </h3>
                <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginBottom: 24 }}>
                  {importMethod === 'pdf'
                    ? `Supports Splash, HY-TEK, FRMN and other PDF formats — select up to ${MAX_FILES} files at once`
                    : importMethod === 'html'
                    ? `Supports Nat'2i HTML format (Tunisia) — select up to ${MAX_FILES} files at once`
                    : special
                    ? `PDF, HTML, Excel or CSV — after parsing you'll pick only the specific athletes to keep. Select up to ${MAX_FILES} files.`
                    : `Supports .xlsx, .xls, and .csv files — select up to ${MAX_FILES} files`}
                </p>

                {/* Combine several files into one meet — e.g. a championship
                    whose results are published as one PDF per day. */}
                <label style={{
                  display: 'inline-flex', alignItems: 'center', gap: 8, margin: '0 auto 20px',
                  fontSize: 13, color: 'var(--color-neutral-700)', cursor: 'pointer',
                }}>
                  <input type="checkbox" checked={combineFiles} disabled={loading}
                    onChange={(e) => setCombineFiles(e.target.checked)} />
                  Combine selected files into a single meet (one file per day)
                </label>
                <div />

                {importMethod === 'excel' && (
                  <div style={{
                    margin: '0 auto 24px', maxWidth: 520, padding: 16, textAlign: 'left',
                    border: '1px dashed var(--color-divider)', background: 'var(--color-neutral-50, var(--color-neutral-100))',
                  }}>
                    <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 4 }}>
                      Fix cut names (Egyptian meets) — optional
                    </div>
                    <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginBottom: 10 }}>
                      Egyptian federation Excel exports cut swimmer names at 15 letters.
                      Attach the meet&apos;s results / meet-program PDFs and the full names
                      will be restored automatically before the preview.
                    </p>
                    <label className="btn btn-ghost" style={{ fontSize: 13, opacity: loading ? 0.5 : 1, pointerEvents: loading ? 'none' : 'auto' }}>
                      {namePdfs.length ? `${namePdfs.length} PDF${namePdfs.length > 1 ? 's' : ''} attached` : 'Attach meet PDFs'}
                      <input type="file" accept=".pdf" multiple className="sr-only" disabled={loading}
                        onChange={(e) => setNamePdfs(Array.from(e.target.files || []))} />
                    </label>
                    {namePdfs.length > 0 && (
                      <button type="button" className="btn btn-ghost" style={{ fontSize: 13, marginLeft: 8 }}
                        onClick={() => setNamePdfs([])}>
                        Clear
                      </button>
                    )}
                  </div>
                )}
                <label className="btn btn-primary" style={{ opacity: loading ? 0.5 : 1, pointerEvents: loading ? 'none' : 'auto' }}>
                  {loading ? 'Reading files…' : `Choose file${allowMultiple ? 's' : ''}`}
                  <input type="file" accept={acceptTypes} multiple={allowMultiple} onChange={handleUpload}
                    style={{ display: 'none' }} disabled={loading} />
                </label>
                <div className="micro" style={{ marginTop: 12, textTransform: 'none', letterSpacing: 0 }}>
                  Next: you check the meet details and results before anything is saved.
                </div>
                <div style={{ marginTop: 16 }}>
                  <button type="button" className="btn btn-ghost" style={{ fontSize: 13 }} disabled={loading} onClick={resetAll}>
                    ← Choose another file type
                  </button>
                </div>
              </div>
            )}

            {/* Step 2: Championship details + editable results */}
            {step === 2 && meet && meet.editedPreview && (
              <div>
                {meetTabs}

                {/* Exclude/include banner for current meet */}
                {meets.length > 1 && (
                  <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'flex-end' }}>
                    <button
                      type="button"
                      onClick={() => toggleExcluded(active)}
                      className="btn btn-ghost"
                      style={{
                        fontSize: 12,
                        color: meet.excluded ? 'var(--asw-fast)' : 'var(--asw-slow)',
                      }}
                    >
                      {meet.excluded ? '↩ Re-include this meet' : '✕ Exclude this meet from import'}
                    </button>
                  </div>
                )}

                {meet.excluded && (
                  <div style={{
                    padding: 40, textAlign: 'center', color: 'var(--color-neutral-400)',
                    border: '1px dashed var(--color-divider)',
                  }}>
                    <div style={{ fontSize: 18, fontWeight: 700, marginBottom: 8 }}>
                      This meet is excluded from import
                    </div>
                    <div style={{ fontSize: 13 }}>
                      {meet.editedPreview?.stats?.total_results || 0} results will be skipped.
                      Click "Re-include" above to add it back.
                    </div>
                  </div>
                )}

                {!meet.excluded && meet.preview?.name_repair && (
                  <div style={{
                    marginBottom: 20, padding: '12px 16px', fontSize: 13,
                    border: '1px solid var(--color-divider)', background: 'var(--color-neutral-50, var(--color-neutral-100))',
                  }}>
                    <strong>Name repair:</strong>{' '}
                    {meet.preview.name_repair.repaired} of {meet.preview.name_repair.checked} cut
                    names restored from the attached PDFs
                    {meet.preview.name_repair.ambiguous > 0 && <> · {meet.preview.name_repair.ambiguous} ambiguous (left as-is)</>}
                    {meet.preview.name_repair.no_match > 0 && <> · {meet.preview.name_repair.no_match} not found in PDFs (likely already complete)</>}
                  </div>
                )}

                {!meet.excluded && <>
                {/* Arab-only toggle */}
                <div
                  onClick={() => toggleArabOnly(active)}
                  role="button"
                  tabIndex={0}
                  aria-pressed={!!meet.arabOnly}
                  className="row-link"
                  onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.currentTarget.click() } }}
                  style={{
                    marginBottom: 20, padding: 20, textAlign: 'center', cursor: 'pointer', userSelect: 'none',
                    border: `2px solid ${meet.arabOnly ? 'var(--asw-fast)' : 'var(--asw-gold)'}`,
                  }}
                >
                  <div style={{
                    fontFamily: 'var(--font-heading)', fontWeight: 800, fontSize: 20,
                    color: meet.arabOnly ? 'var(--asw-fast)' : 'var(--asw-gold)',
                  }}>
                    {meet.arabOnly ? '✓ Arab swimmers only — ON' : 'Importing ALL swimmers'}
                  </div>
                  <div style={{ marginTop: 6, fontSize: 13, color: meet.arabOnly ? 'var(--asw-fast)' : 'var(--asw-gold)' }}>
                    {meet.arabOnly
                      ? `Filtered: only Arab/GCC swimmers kept (${meet.editedPreview.stats.total_results} results)`
                      : 'Click here to import ONLY Arab/GCC swimmers from this meet'}
                  </div>
                </div>

                {/* Meet warnings */}
                {meet.meetWarnings.length > 0 && (
                  <div style={{ marginBottom: 16, display: 'flex', flexDirection: 'column', gap: 8 }}>
                    {meet.meetWarnings.map((w, i) => {
                      const color = w.type === 'exact_duplicate' ? 'var(--asw-slow)'
                        : w.type === 'partial_new' ? 'var(--asw-gold)'
                        : w.type === 'different_pool' ? 'var(--color-accent)'
                        : 'var(--color-neutral-700)'
                      return (
                        <div key={i} style={{ border: `1px solid ${color}`, padding: '12px 16px', fontSize: 13 }}>
                          <div style={{ fontWeight: 700, marginBottom: 4, color }}>
                            {w.type === 'exact_duplicate' ? 'Duplicate meet detected'
                              : w.type === 'partial_new' ? 'Existing meet — new events found'
                              : w.type === 'different_pool' ? 'Same meet, different pool'
                              : 'Similar meet found'}
                          </div>
                          <div>{w.message}</div>
                          <div className="micro" style={{ marginTop: 4 }}>
                            Existing: {w.db_results} results, {w.db_events} events, {w.db_swimmers} swimmers
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}

                {/* Stats bar */}
                <StatCells items={[
                  [meet.editedPreview.stats.total_swimmers, 'Swimmers'],
                  [meet.editedPreview.stats.total_results, 'Results'],
                  [meet.editedPreview.stats.total_events, 'Events'],
                  [meet.editedPreview.meet.format?.toUpperCase() || '—', 'Format detected'],
                ]} />

                {/* Championship details form */}
                <div style={{ border: '1px solid var(--color-divider)', padding: 20, marginBottom: 16 }}>
                  <div className="kicker" style={{ marginBottom: 4 }}>Championship details</div>
                  <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginBottom: 16 }}>
                    Review and complete the championship information. Fields marked with * are required.
                  </p>

                  {/* Target meet: create new or add into an existing one */}
                  <div className="field" style={{ marginBottom: 16, background: 'var(--color-accent-100)', padding: 12 }}>
                    <label htmlFor="imp-import-into">Import into</label>
                    <select
                      id="imp-import-into" className="select"
                      value={meet.existingChampId}
                      onChange={(e) => updateMeet(active, { existingChampId: e.target.value })}
                    >
                      <option value="">New championship — fill the form below</option>
                      {existingMeets.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name} ({c.date}{c.results_count ? `, ${c.results_count} results` : ', no results yet'})
                        </option>
                      ))}
                    </select>
                    {meet.existingChampId && (
                      <p style={{ fontSize: 12, color: 'var(--color-accent-700)', margin: '6px 0 0' }}>
                        Results will be added to this meet — the form below is ignored. Re-imported duplicates are skipped automatically.
                      </p>
                    )}
                  </div>

                  {!meet.existingChampId && (
                    <>
                      <div className="grid-2" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                        <div className="field" style={{ gridColumn: '1 / -1' }}>
                          <label htmlFor="imp-championship-name">Championship name *</label>
                          <input
                            id="imp-championship-name" className="input" type="text" value={meet.champForm.name}
                            onChange={(e) => setChampForm({ name: e.target.value })}
                            placeholder="e.g. Championnat du Liban 25 M" required
                            style={{ borderColor: meet.champForm.name ? 'var(--asw-fast)' : 'var(--asw-slow)' }}
                          />
                        </div>

                        <div className="field">
                          <label htmlFor="imp-country">Country *</label>
                          <select
                            id="imp-country" className="select" value={meet.champForm.country}
                            onChange={(e) => setChampForm({ country: e.target.value, zone: '' })} required
                            style={{ borderColor: meet.champForm.country ? 'var(--asw-fast)' : 'var(--asw-slow)' }}
                          >
                            <option value="">Select country</option>
                            {countries.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                          </select>
                        </div>

                        <div className="field">
                          <label htmlFor="imp-pool">Pool *</label>
                          <select
                            id="imp-pool" className="select" value={meet.champForm.pool}
                            onChange={(e) => setChampForm({ pool: e.target.value })}
                          >
                            {POOL_TYPES.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
                          </select>
                        </div>

                        <div className="field">
                          <label htmlFor="imp-start-date">Start date *</label>
                          <input
                            id="imp-start-date" className="input" type="date" value={meet.champForm.date}
                            onChange={(e) => {
                              const v = e.target.value
                              const patch = { date: v }
                              if (!meet.champForm.end_date && v) patch.end_date = v
                              setChampForm(patch)
                            }} required
                            style={{ borderColor: meet.champForm.date ? 'var(--asw-fast)' : 'var(--asw-slow)' }}
                          />
                        </div>

                        <div className="field">
                          <label htmlFor="imp-end-date">End date</label>
                          <input
                            id="imp-end-date" className="input" type="date" value={meet.champForm.end_date}
                            min={meet.champForm.date || undefined}
                            onChange={(e) => setChampForm({ end_date: e.target.value })}
                          />
                        </div>

                        <div className="field" style={{ gridColumn: '1 / -1' }}>
                          <label htmlFor="imp-location">Location</label>
                          <input
                            id="imp-location" className="input" type="text" value={meet.champForm.location}
                            onChange={(e) => setChampForm({ location: e.target.value })}
                            placeholder="City / Venue"
                          />
                        </div>
                      </div>

                      {/* Classification section */}
                      <div className="rule-t" style={{ marginTop: 16, paddingTop: 16 }}>
                        <div className="micro" style={{ marginBottom: 10 }}>Classification</div>
                        <div className="grid-2" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                          <div className="field">
                            <label htmlFor="imp-classification">Classification</label>
                            <select
                              id="imp-classification" className="select" value={meet.champForm.classification}
                              onChange={(e) => setChampForm({ classification: e.target.value, sub_classification: '' })}
                            >
                              <option value="">Select…</option>
                              {classifications.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                            </select>
                          </div>
                          <div className="field">
                            <label htmlFor="imp-sub-classification">Sub classification</label>
                            <select
                              id="imp-sub-classification" className="select" value={meet.champForm.sub_classification}
                              onChange={(e) => setChampForm({ sub_classification: e.target.value })}
                              disabled={!subClassifications.length}
                            >
                              <option value="">Select…</option>
                              {subClassifications.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                            </select>
                          </div>
                        </div>
                        {isRegional && (
                          <div className="field" style={{ marginTop: 16 }}>
                            <label htmlFor="imp-zone">Zone</label>
                            <select
                              id="imp-zone" className="select" value={meet.champForm.zone || ''}
                              onChange={(e) => setChampForm({ zone: e.target.value })}
                              disabled={!activeCountry}
                            >
                              <option value="">{activeCountry ? 'Select…' : 'Pick a country first'}</option>
                              {zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
                            </select>
                          </div>
                        )}
                        {includedMeets.length > 1 && (
                          <button
                            type="button"
                            onClick={applyClassificationToAllIncluded}
                            style={{
                              marginTop: 12, padding: '8px 16px', cursor: 'pointer',
                              border: '1px solid var(--asw-fast)', borderRadius: 0,
                              background: 'transparent', color: 'var(--asw-fast)',
                              fontSize: 13, fontWeight: 600,
                            }}
                          >
                            Apply country + classification to all {includedMeets.length} included meets
                          </button>
                        )}
                      </div>

                      {/* Gender display + category mapping */}
                      <div className="rule-t" style={{ marginTop: 16, paddingTop: 16 }}>
                        <div className="micro" style={{ marginBottom: 10 }}>Gender display</div>
                        <div className="field">
                          <label htmlFor="imp-how-to-label-gender-tabs">How to label gender tabs</label>
                          <select
                            id="imp-how-to-label-gender-tabs" className="select"
                            value={meet.champForm.gender_display || ''}
                            onChange={(e) => setChampForm({ gender_display: e.target.value })}
                          >
                            <option value="">Auto-detect</option>
                            <option value="men_women">Men / Women</option>
                            <option value="boys_girls">Boys / Girls</option>
                            <option value="all">Men / Women / Boys / Girls</option>
                          </select>
                        </div>

                        {/* When "all" mode: map each detected category to men/boys */}
                        {meet.champForm.gender_display === 'all' && (() => {
                          const cats = [...new Set(
                            (meet.editedPreview?.events || [])
                              .map((e) => e.age_group)
                              .filter(Boolean)
                          )].sort()
                          if (!cats.length) return (
                            <div className="micro" style={{ marginTop: 8, textTransform: 'none', letterSpacing: 0 }}>
                              No age categories detected in this file.
                            </div>
                          )
                          const map = meet.champForm.category_gender_map || {}
                          return (
                            <div style={{ marginTop: 10 }}>
                              <div className="micro" style={{ marginBottom: 6, textTransform: 'none', letterSpacing: 0 }}>
                                Assign each category to Men/Women or Boys/Girls:
                              </div>
                              {cats.map((cat) => (
                                <div key={cat} style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 6 }}>
                                  <span style={{ fontWeight: 600, fontSize: 13, width: 140 }}>{cat}</span>
                                  <select
                                    className="select"
                                    aria-label={`Gender labels for ${cat}`}
                                    style={{ fontSize: 13, padding: '4px 8px' }}
                                    value={map[cat] || 'men'}
                                    onChange={(e) => setChampForm({
                                      category_gender_map: { ...map, [cat]: e.target.value }
                                    })}
                                  >
                                    <option value="men">Men / Women</option>
                                    <option value="boys">Boys / Girls</option>
                                  </select>
                                </div>
                              ))}
                            </div>
                          )
                        })()}
                      </div>
                    </>
                  )}
                </div>

                {/* Day-by-day program — planned here, saved when the import is confirmed */}
                <div style={{ marginBottom: 16 }}>
                  {(meet.editedPreview.program || []).length > 0 ? (
                    <DetectedProgram
                      program={meet.editedPreview.program}
                      startDate={meet.champForm.date}
                    />
                  ) : meet.existingChampId ? (
                    <MeetProgramEditor champId={Number(meet.existingChampId)} />
                  ) : meet.champForm.date && meet.editedPreview?.events?.length > 0 ? (
                    <DragDropProgramEditor
                      preview={meet.editedPreview}
                      startDate={meet.champForm.date}
                      endDate={meet.champForm.end_date}
                      items={meet.programItems || []}
                      onChange={(items) => updateMeet(active, { programItems: items })}
                    />
                  ) : meet.champForm.date ? (
                    <LocalProgramEditor
                      startDate={meet.champForm.date}
                      endDate={meet.champForm.end_date}
                      items={meet.programItems || []}
                      onChange={(items) => updateMeet(active, { programItems: items })}
                    />
                  ) : (
                    <div className="micro" style={{ border: '1px solid var(--color-divider)', padding: '10px 16px', textTransform: 'none', letterSpacing: 0 }}>
                      Set the meet start date above to plan the day-by-day program.
                    </div>
                  )}
                </div>

                {/* Editable results table */}
                <div style={{ marginBottom: 16 }}>
                  <EditableResultsTable
                    key={meet.importId}
                    preview={meet.editedPreview}
                    onPreviewChange={(p) => updateMeet(active, { editedPreview: p })}
                  />
                </div>

                </>}

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 12, alignItems: 'center' }}>
                  {meets.length > 1 && includedMeets.length === 0 && (
                    <span style={{ fontSize: 13, color: 'var(--asw-slow)' }}>
                      All meets are excluded — include at least one to continue
                    </span>
                  )}
                  {!allFormsComplete && includedMeets.length > 0 && (
                    <span style={{ fontSize: 13, color: 'var(--asw-gold)', textAlign: 'right' }}>
                      {meets.length > 1 ? 'Missing required fields on: ' : 'Missing required fields: '}
                      {meets.map((m, i) => (!m.excluded && !formComplete(m)) ? (
                        <button
                          key={m.importId} type="button"
                          onClick={() => setActive(i)}
                          style={{
                            // Fitts's Law: 32px tall target for the inline link
                            display: 'inline-flex', alignItems: 'center', minHeight: 32,
                            background: 'none', border: 'none', padding: 0, margin: '0 0 0 4px',
                            font: 'inherit', color: 'var(--asw-gold)', fontWeight: 700,
                            textDecoration: 'underline', cursor: 'pointer',
                          }}
                        >
                          {meets.length > 1 ? `${m.champForm.name || m.fileName} (${missingFields(m).join(', ')})` : missingFields(m).join(', ')}
                        </button>
                      ) : null)}
                    </span>
                  )}
                  {meets.length > 1 && includedMeets.length > 0 && includedMeets.length < meets.length && (
                    <span style={{ fontSize: 13, color: 'var(--color-neutral-400)' }}>
                      {meets.length - includedMeets.length} meet{meets.length - includedMeets.length > 1 ? 's' : ''} excluded
                    </span>
                  )}
                  <button
                    type="button" className="btn btn-secondary"
                    disabled={loading}
                    onClick={() => {
                      // going back throws away the parsed files and every edit made here, so ask first
                      if (!window.confirm('Go back to the upload step? The parsed files and any edits you made here will be discarded.')) return
                      setStep(1); setMeets([]); setActive(0)
                    }}
                  >
                    Back
                  </button>
                  <button
                    type="button" className="btn btn-primary"
                    onClick={handleMatch} disabled={loading || !allFormsComplete || includedMeets.length === 0}
                  >
                    {loading ? (loadingMsg || 'Matching swimmers…') : 'Next: Match swimmers →'}
                  </button>
                </div>
              </div>
            )}

            {/* Step 3: Match & confirm */}
            {step === 3 && meet && (
              <div>
                {!specialExcel && meetTabs}

                {specialExcel && (
                  <SpecialAthletesReview
                    meets={meets}
                    setAthleteDecision={setAthleteDecision}
                    setAthleteDecisions={setAthleteDecisions}
                  />
                )}

                {!specialExcel && <>
                <div style={{ border: '1px solid var(--color-divider)', padding: 20, marginBottom: 16 }}>
                  <div className="kicker" style={{ marginBottom: 14 }}>
                    {special ? 'Pick athletes to keep' : 'Swimmer matching'}{meets.length > 1 ? ` — ${meet.champForm.name || meet.fileName}` : ''}
                  </div>
                  {special ? (
                    <>
                      <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginTop: -6, marginBottom: 14 }}>
                        Only the athletes you tick are imported — everyone else (and all relay/team results) is left out. Search by name to find them.
                      </p>
                      <StatCells items={[
                        [meet.matches.length, 'Athletes in file'],
                        [Object.keys(meet.decisions || {}).length, 'Selected to keep'],
                      ]} />
                      <input
                        className="input"
                        aria-label="Search athletes by name"
                        placeholder="Search athletes by name…"
                        value={specialSearch}
                        onChange={(e) => setSpecialSearch(e.target.value)}
                        style={{ marginTop: 14, width: '100%', maxWidth: 420 }}
                      />
                    </>
                  ) : (
                    <StatCells items={[
                      [meet.matchStats.exact_matches || 0, 'Exact matches'],
                      [meet.matchStats.fuzzy_matches || 0, 'Fuzzy matches'],
                      [meet.matchStats.new_swimmers || 0, 'New swimmers'],
                    ]} />
                  )}
                </div>

                {/* Selective Attention / Pareto: exact matches need no decision, so
                    the table opens on the few close-but-not-exact names */}
                {!special && reviewCount > 0 && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: 12 }}>
                    <Seg
                      value={effMatchView}
                      onChange={setMatchView}
                      options={[
                        { value: 'review', label: `Worth a look (${reviewCount})` },
                        { value: 'all', label: `All swimmers (${meet.matches.length})` },
                      ]}
                    />
                    <span className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>
                      Close but not exact name matches. Everything else was decided automatically — you can still change it under All swimmers.
                    </span>
                  </div>
                )}
                {!special && reviewCount === 0 && meet.matches.length > 0 && (
                  <div className="micro" style={{ textTransform: 'none', letterSpacing: 0, marginBottom: 12, color: 'var(--asw-fast)' }}>
                    ✓ No uncertain matches in this meet — every swimmer is an exact match or new.
                  </div>
                )}

                {/* Matches table. Not drawn while the import runs: every progress
                    update would redraw the whole list for nothing. */}
                {loading ? (
                  <div className="micro" style={{ textTransform: 'none', letterSpacing: 0, margin: '8px 0 16px' }}>
                    Importing {meet.matches.length.toLocaleString()} swimmers — you can leave this page open; it finishes on the server.
                  </div>
                ) : (() => {
                  const shown = meet.matches
                    .filter((m) => (special
                      ? (!specialSearch || m.parsed_name.toLowerCase().includes(specialSearch.trim().toLowerCase()))
                      : (effMatchView === 'all' || needsReview(m))))
                  return (
                <div style={{ border: '1px solid var(--color-divider)', marginBottom: 16 }}>
                  <div className="table-scroll" style={{ maxHeight: 500, overflowY: 'auto' }}>
                    <table className="table">
                      <thead>
                        <tr>
                          {special && <th style={{ width: 54 }}>Keep</th>}
                          <th>Parsed name</th>
                          <th>Match</th>
                          <th>Confidence</th>
                          {!special && <th>Action</th>}
                        </tr>
                      </thead>
                      <tbody>
                        {shown.slice(0, matchLimit).map((m, i) => (
                          <tr key={i}>
                            {special && (
                              <td style={{ textAlign: 'center' }}>
                                <input
                                  type="checkbox"
                                  aria-label={`Keep ${m.parsed_name}`}
                                  style={{ width: 18, height: 18, cursor: 'pointer' }}
                                  checked={!!meet.decisions[m.parsed_name]}
                                  onChange={(e) => toggleKeep(m, e.target.checked)}
                                />
                              </td>
                            )}
                            <td>
                              <div style={{ fontWeight: 600 }}>{m.parsed_name}</div>
                              <div className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>
                                {m.nationality_code && <span style={{ marginRight: 8 }}>{m.nationality_code}</span>}
                                {m.birth_year > 0 && <span>Born {m.birth_year}</span>}
                              </div>
                            </td>
                            <td>
                              {m.matched_swimmer ? (
                                <div>
                                  <div>{m.matched_swimmer.name}</div>
                                  <div className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>{m.matched_swimmer.nationality}</div>
                                </div>
                              ) : (
                                <span className="text-muted" style={{ fontStyle: 'italic' }}>No match</span>
                              )}
                            </td>
                            <td>
                              <span
                                className="tag asw-num"
                                style={{
                                  color: m.confidence >= 90 ? 'var(--asw-fast)' : m.confidence >= 75 ? 'var(--asw-gold)' : 'var(--color-neutral-700)',
                                  border: `1px solid ${m.confidence >= 90 ? 'var(--asw-fast)' : m.confidence >= 75 ? 'var(--asw-gold)' : 'var(--color-divider)'}`,
                                  fontWeight: 600,
                                }}
                              >
                                {m.confidence}%
                              </span>
                            </td>
                            {!special && (
                            <td>
                              <select
                                className="select"
                                aria-label={`Action for ${m.parsed_name}`}
                                style={{ width: 'auto', minHeight: 32, fontSize: 13 }}
                                value={meet.decisions[m.parsed_name]?.action || 'create'}
                                onChange={(e) => updateDecision(m.parsed_name, e.target.value,
                                  e.target.value === 'match' ? m.matched_swimmer?.id : undefined)}
                              >
                                {m.matched_swimmer && (
                                  <option value="match">Use existing: {m.matched_swimmer.name}</option>
                                )}
                                <option value="create">Create new swimmer</option>
                                <option value="skip">Skip</option>
                              </select>
                            </td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {shown.length > matchLimit && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', padding: '10px 12px', borderTop: '1px solid var(--color-divider)' }}>
                      <span className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>
                        Showing {matchLimit.toLocaleString()} of {shown.length.toLocaleString()} — the rest are imported as decided automatically.
                      </span>
                      <button type="button" className="btn btn-secondary" onClick={() => setMatchLimit((n) => n + MATCH_PAGE)}>
                        Show {Math.min(MATCH_PAGE, shown.length - matchLimit)} more
                      </button>
                    </div>
                  )}
                </div>
                  )
                })()}
                </>}

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 12 }}>
                  <button type="button" className="btn btn-secondary" disabled={loading}
                    onClick={() => {
                      if (specialExcel) {
                        if (!window.confirm('Go back to the upload step? The parsed file and your athlete choices will be discarded.')) return
                        setStep(1); setMeets([]); setActive(0)
                      } else { setStep(2) }
                    }}>Back</button>
                  <button type="button" className="btn btn-primary" onClick={handleConfirm}
                    disabled={loading
                      || (special && meets.reduce((n, m) => n + Object.keys(m.decisions || {}).length, 0) === 0)
                      || (specialExcel && meets.reduce((n, m) => n + Object.keys(m.decisions || {}).length, 0) === 0)}>
                    {loading ? (loadingMsg || 'Importing…')
                      : specialExcel ? 'Import onto profiles ✓'
                      : meets.length > 1 ? `Confirm import (${meets.length} meets) ✓` : 'Confirm import ✓'}
                  </button>
                </div>
              </div>
            )}

            {/* Step 4: Done — special-excel batches get one aggregate summary
                (2,000+ per-meet tabs would be unusable) */}
            {step === 4 && specialExcel && batchResult && (
              <div style={{ border: '1px solid var(--color-divider)', padding: 24 }}>
                <div style={{ marginBottom: 18 }}>
                  <Done title="Batch import complete">The swims are on the swimmers' profiles now.</Done>
                </div>
                <div style={{ display: 'flex', gap: 32, flexWrap: 'wrap', marginBottom: 16 }}>
                  {[['Meets imported', batchResult.meets_done],
                    ['Meets failed', batchResult.meets_failed],
                    ['Results', batchResult.created_results],
                    ['New swimmers', batchResult.created_swimmers],
                    ['Matched swimmers', batchResult.matched_swimmers],
                    ['Skipped results', batchResult.skipped_results]].map(([label, n]) => (
                    <div key={label}>
                      <div className="asw-num" style={{ fontSize: 24, fontWeight: 700 }}>{(n ?? 0).toLocaleString()}</div>
                      <div style={{ fontSize: 12, color: 'var(--color-neutral-700)' }}>{label}</div>
                    </div>
                  ))}
                </div>
                <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginBottom: 16 }}>
                  Every swim landed on a swimmer profile; the meets were created unpublished,
                  so they stay out of the championships list and calendar.
                </p>
                {(batchResult.failures || []).length > 0 && (
                  <div style={{ marginBottom: 16 }}>
                    <div className="kicker" style={{ marginBottom: 8 }}>Failures</div>
                    {batchResult.failures.map((f, i) => (
                      <div key={i} style={{ fontSize: 13, color: 'var(--asw-slow)', marginBottom: 4 }}>
                        {f.meet}: {f.error}
                      </div>
                    ))}
                  </div>
                )}
                <button type="button" className="btn btn-primary" onClick={resetAll}>Import another file</button>
              </div>
            )}
            {step === 4 && !(specialExcel && batchResult) && (
              <DoneStep meets={meets} active={active} meetTabs={meetTabs} resetAll={resetAll}
                backToMeetId={presetLiveDay && presetChampId ? presetChampId : null}
                existingMeets={existingMeets} countries={countries} classifications={classifications} />
            )}
          </>
        )}
      </div>
    </div>
  )
}

// "Upload Special Excel": review each athlete once, aggregated across every
// uploaded meet. One decision (merge with existing / create new / skip) is
// written to every meet that lists that athlete, so the imported swims all
// land on the same profile.
function SpecialAthletesReview({ meets, setAthleteDecision, setAthleteDecisions }) {
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState(null)
  // per-athlete picked merge target chosen via search: { [name]: {id, name} }
  const [pickedTargets, setPickedTargets] = useState({})
  const [searchText, setSearchText] = useState('')
  const [searchResults, setSearchResults] = useState([])
  const [searching, setSearching] = useState(false)

  // Aggregate athletes across every INCLUDED meet, keyed by parsed name.
  const athletes = useMemo(() => {
    const byName = {}
    meets.forEach((meet) => {
      if (meet.excluded) return
      const champName = meet.champForm?.name || meet.fileName || ''
      const champDate = meet.champForm?.date || ''
      ;(meet.matches || []).forEach((mt) => {
        const key = mt.parsed_name || mt.name_upper
        if (!key) return
        if (!byName[key]) {
          byName[key] = {
            name: key,
            birth_year: mt.birth_year,
            date_of_birth: mt.date_of_birth || '',
            nationality_code: mt.nationality_code,
            gender: mt.gender,
            clubs: new Set(),
            matched_swimmer: mt.matched_swimmer || null,
            match_type: mt.match_type,
            confidence: mt.confidence,
            decision: meet.decisions?.[key] || null,
            source_order: mt.source_order ?? null,
            swims: [],
          }
        }
        const a = byName[key]
        if (mt.source_order != null && (a.source_order == null || mt.source_order < a.source_order)) {
          a.source_order = mt.source_order
        }
        if (!a.date_of_birth && mt.date_of_birth) a.date_of_birth = mt.date_of_birth
        if (!a.birth_year && mt.birth_year) a.birth_year = mt.birth_year
        if (mt.club) a.clubs.add(mt.club)
        if (!a.matched_swimmer && mt.matched_swimmer) {
          a.matched_swimmer = mt.matched_swimmer
          a.match_type = mt.match_type
          a.confidence = mt.confidence
        }
        if (!a.decision && meet.decisions?.[key]) a.decision = meet.decisions[key]
        ;(meet.editedPreview?.events || []).forEach((ev) => {
          if (ev.is_relay) return
          ;(ev.results || []).forEach((r) => {
            if (r.swimmer_name === key) {
              a.swims.push({
                meet: champName,
                date: champDate,
                event: ev.event_name,
                round: ev.round_type,
                time: r.time_text,
                category: r.category || '',
              })
            }
          })
        })
      })
    })
    // Mirror the SOURCE FILE's order: sort by the global row index the parser
    // recorded (min across meets — a multi-meet Excel splits athletes across
    // many per-meet lists). Stable sort keeps first-appearance order for old
    // parses that carry no source_order.
    return Object.values(byName)
      .map((a) => ({ ...a, clubs: Array.from(a.clubs) }))
      .sort((x, y) => (x.source_order ?? Infinity) - (y.source_order ?? Infinity))
  }, [meets])

  const kept = athletes.filter((a) => a.decision && a.decision.action !== 'skip').length
  const filtered = query
    ? athletes.filter((a) => a.name.toLowerCase().includes(query.toLowerCase()))
    : athletes

  // current action for an athlete's dropdown
  const actionOf = (a) => a.decision?.action || 'create'

  // The decision an athlete gets by default (same rule as autoDecisions):
  // merge when the match is trustworthy, otherwise create a new profile.
  const defaultDecision = (a) =>
    (a.matched_swimmer && (a.match_type === 'exact' || a.match_type === 'variant' || (a.match_type === 'fuzzy' && a.confidence >= 92)))
      ? { action: 'match', swimmer_id: a.matched_swimmer.id }
      : { action: 'create', auto: true }

  // Bulk keep/skip over the athletes currently shown (all, or the search
  // subset) — lets the admin import just one swimmer from a big file:
  // Skip all, search the name, Keep shown (or set their dropdown).
  const keepShown = () => setAthleteDecisions(Object.fromEntries(
    filtered.map((a) => [a.name, a.decision && a.decision.action !== 'skip' ? a.decision : defaultDecision(a)])
  ))
  const skipShown = () => setAthleteDecisions(Object.fromEntries(filtered.map((a) => [a.name, null])))

  const setAction = (a, value) => {
    if (value === 'skip') { setAthleteDecision(a.name, null); return }
    if (value === 'match') {
      const id = a.matched_swimmer?.id
      if (id) setAthleteDecision(a.name, { action: 'match', swimmer_id: id })
      return
    }
    if (value === 'match_picked') {
      const t = pickedTargets[a.name]
      if (t) setAthleteDecision(a.name, { action: 'match', swimmer_id: t.id })
      return
    }
    setAthleteDecision(a.name, { action: 'create' })
  }

  // Admin-edited swimmer details ("all details editable"): stored on the
  // decision and applied by the backend when the profile is created.
  // Editing implies human review, so any auto flag is dropped.
  const setOverride = (a, field, value) => {
    const { auto, ...base } = (a.decision && a.decision.action !== 'skip')
      ? a.decision : { action: 'create' }
    const overrides = { ...(base.overrides || {}) }
    if (value === '' || value == null) delete overrides[field]
    else overrides[field] = value
    setAthleteDecision(a.name, {
      ...base,
      overrides: Object.keys(overrides).length ? overrides : undefined,
    })
  }

  const runSearch = async (text) => {
    setSearchText(text)
    if (!text || text.length < 2) { setSearchResults([]); return }
    setSearching(true)
    try {
      const res = await searchSwimmers(text, { page_size: 8 })
      const list = res.data?.results || res.data || []
      setSearchResults(Array.isArray(list) ? list : [])
    } catch {
      setSearchResults([])
    } finally {
      setSearching(false)
    }
  }

  const pickTarget = (a, sw) => {
    setPickedTargets((p) => ({ ...p, [a.name]: { id: sw.id, name: sw.name } }))
    setAthleteDecision(a.name, { action: 'match', swimmer_id: sw.id })
    setSearchText('')
    setSearchResults([])
  }

  return (
    <div>
      <div style={{ border: '1px solid var(--color-divider)', padding: 20, marginBottom: 16 }}>
        <div className="kicker" style={{ marginBottom: 6 }}>Review athletes</div>
        <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginTop: -2, marginBottom: 14 }}>
          Every swim lands on a swimmer profile — the meets are imported unpublished, so
          they show on the profile with full meet info but never appear in the results list.
          For each athlete, merge with an existing profile or create a new one.
        </p>
        <StatCells items={[
          [athletes.length, 'Athletes in file'],
          [kept, 'Will be imported'],
          [athletes.reduce((n, a) => n + a.swims.length, 0), 'Swims total'],
        ]} />
        <input
          className="input"
          aria-label="Search athletes by name"
          placeholder="Search athletes by name…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          style={{ marginTop: 14, width: '100%', maxWidth: 420 }}
        />
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginTop: 10 }}>
          <button type="button" className="btn btn-secondary" style={{ fontSize: 12, padding: '4px 12px' }} onClick={keepShown}>
            Keep {query ? `shown (${filtered.length})` : `all (${athletes.length})`}
          </button>
          <button type="button" className="btn btn-secondary" style={{ fontSize: 12, padding: '4px 12px' }} onClick={skipShown}>
            Skip {query ? `shown (${filtered.length})` : `all (${athletes.length})`}
          </button>
          <span className="micro" style={{ textTransform: 'none', letterSpacing: 0, color: 'var(--color-neutral-700)' }}>
            To import one swimmer only: Skip all, then search their name and press Keep shown.
          </span>
        </div>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 16 }}>
        {filtered.length === 0 && (
          <Empty label={query ? 'No athletes match this search' : 'No athletes found in this file'}
            hint={query ? 'Clear the search box to see every athlete.' : 'Go back and check that the file has an athlete on every row.'} />
        )}
        {filtered.map((a) => {
          const isOpen = expanded === a.name
          const act = actionOf(a)
          const skipped = act === 'skip' || !a.decision
          const picked = pickedTargets[a.name]
          return (
            <div key={a.name} style={{
              border: '1px solid var(--color-divider)',
              opacity: skipped ? 0.6 : 1,
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '12px 16px', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  onClick={() => setExpanded(isOpen ? null : a.name)}
                  aria-expanded={isOpen}
                  style={{ border: 'none', background: 'none', cursor: 'pointer', font: 'inherit', color: 'inherit', textAlign: 'left', flex: '1 1 220px' }}
                >
                  <div style={{ fontWeight: 700 }}>{a.name}</div>
                  <div className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>
                    {a.nationality_code && <span style={{ marginRight: 8 }}>{a.nationality_code}</span>}
                    {a.date_of_birth
                      ? <span style={{ marginRight: 8 }}>DOB {a.date_of_birth}</span>
                      : (a.birth_year > 0 && <span style={{ marginRight: 8 }}>Born {a.birth_year}</span>)}
                    {a.gender && <span style={{ marginRight: 8 }}>{a.gender}</span>}
                    <span>{a.swims.length} swim{a.swims.length === 1 ? '' : 's'}</span>
                    {a.clubs.length > 0 && <span style={{ marginLeft: 8 }}>· {a.clubs.join(', ')}</span>}
                  </div>
                  {a.matched_swimmer && (
                    <div className="micro" style={{ textTransform: 'none', letterSpacing: 0, color: 'var(--asw-fast)' }}>
                      Suggested match: {a.matched_swimmer.name} ({a.confidence}%)
                    </div>
                  )}
                </button>
                <select
                  className="select"
                  aria-label={`Action for ${a.name}`}
                  style={{ width: 'auto', minHeight: 32, fontSize: 13 }}
                  value={act === 'match' && picked && a.decision?.swimmer_id === picked.id ? 'match_picked' : act}
                  onChange={(e) => setAction(a, e.target.value)}
                >
                  {a.matched_swimmer && <option value="match">Merge: {a.matched_swimmer.name}</option>}
                  {picked && <option value="match_picked">Merge: {picked.name}</option>}
                  <option value="create">Create new swimmer</option>
                  <option value="skip">Skip</option>
                </select>
                <button type="button" className="btn btn-ghost" style={{ fontSize: 12 }}
                  aria-expanded={isOpen} aria-label={`${isOpen ? 'Hide' : 'Show'} details for ${a.name}`}
                  onClick={() => setExpanded(isOpen ? null : a.name)}>
                  {isOpen ? 'Hide' : 'Details'}
                </button>
              </div>

              {isOpen && (
                <div style={{ borderTop: '1px solid var(--color-divider)', padding: 16 }}>
                  {/* Editable swimmer details (applied when creating the profile) */}
                  <div style={{ marginBottom: 14 }}>
                    <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 6 }}>
                      Swimmer details{act === 'match' ? ' (used only when creating a new profile)' : ''}
                    </div>
                    <div className="micro" style={{ textTransform: 'none', letterSpacing: 0, marginBottom: 6 }}>
                      {a.date_of_birth
                        ? `Date of birth: ${a.date_of_birth}`
                        : a.birth_year > 0
                          ? `Year of birth: ${a.birth_year} (no full DOB in file)`
                          : 'No birth info in file'}
                    </div>
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                      <input className="input" aria-label="Name" style={{ flex: '2 1 200px' }} placeholder="Name"
                        value={a.decision?.overrides?.name ?? a.name}
                        onChange={(e) => setOverride(a, 'name', e.target.value === a.name ? '' : e.target.value)} />
                      <input className="input" aria-label="Nationality code (3 letters)" style={{ flex: '0 1 110px' }} placeholder="Nat. code" maxLength={3}
                        value={a.decision?.overrides?.nationality_code ?? (a.nationality_code || '')}
                        onChange={(e) => setOverride(a, 'nationality_code', e.target.value.toUpperCase() === (a.nationality_code || '') ? '' : e.target.value.toUpperCase())} />
                      <input className="input" aria-label="Birth year" style={{ flex: '0 1 110px' }} placeholder="Birth year" inputMode="numeric"
                        value={a.decision?.overrides?.birth_year ?? (a.birth_year || '')}
                        onChange={(e) => setOverride(a, 'birth_year', e.target.value.replace(/\D/g, '') === String(a.birth_year || '') ? '' : e.target.value.replace(/\D/g, ''))} />
                      <select className="select" aria-label="Gender" style={{ flex: '0 1 110px', width: 'auto' }}
                        value={a.decision?.overrides?.gender ?? (a.gender || '')}
                        onChange={(e) => setOverride(a, 'gender', e.target.value === (a.gender || '') ? '' : e.target.value)}>
                        <option value="">Gender</option>
                        <option value="M">M</option>
                        <option value="F">F</option>
                      </select>
                      <input className="input" aria-label="Club" style={{ flex: '2 1 180px' }} placeholder="Club"
                        value={a.decision?.overrides?.club ?? (a.clubs[0] || '')}
                        onChange={(e) => setOverride(a, 'club', e.target.value === (a.clubs[0] || '') ? '' : e.target.value)} />
                    </div>
                  </div>

                  {/* Merge with a different existing swimmer */}
                  <div style={{ marginBottom: 14 }}>
                    <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 6 }}>Merge with a different existing swimmer</div>
                    <input
                      className="input"
                      aria-label="Search existing swimmers"
                      placeholder="Search existing swimmers…"
                      value={expanded === a.name ? searchText : ''}
                      onChange={(e) => runSearch(e.target.value)}
                      style={{ width: '100%', maxWidth: 360 }}
                    />
                    {searching && <div className="micro" role="status" style={{ marginTop: 6 }}>Searching…</div>}
                    {searchResults.length > 0 && (
                      <div style={{ marginTop: 8, display: 'flex', flexDirection: 'column', gap: 4, maxWidth: 360 }}>
                        {searchResults.map((sw) => (
                          <button key={sw.id} type="button" className="btn btn-ghost"
                            style={{ fontSize: 13, textAlign: 'left', justifyContent: 'flex-start' }}
                            onClick={() => pickTarget(a, sw)}>
                            {sw.name} {sw.nationality ? `· ${sw.nationality}` : ''} {sw.date_of_birth ? `· ${sw.date_of_birth}` : ''}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Swim list */}
                  <div className="table-scroll" style={{ maxHeight: 320, overflowY: 'auto' }}>
                    <table className="table">
                      <thead>
                        <tr>
                          <th>Meet</th>
                          <th>Date</th>
                          <th>Event</th>
                          <th>Round</th>
                          <th>Time</th>
                        </tr>
                      </thead>
                      <tbody>
                        {a.swims.map((s, i) => (
                          <tr key={i}>
                            <td>{s.meet}</td>
                            <td className="asw-num">{s.date}</td>
                            <td>{s.event}</td>
                            <td>{s.round}</td>
                            <td className="asw-num">{s.time}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

function DoneStep({ meets, active, meetTabs, resetAll, backToMeetId, existingMeets, countries, classifications }) {
  const [cleanupChampId, setCleanupChampId] = useState(null)
  const [swimmers, setSwimmers] = useState([])
  const [selected, setSelected] = useState(new Set())
  const [cleanupLoading, setCleanupLoading] = useState(false)
  const [cleanupDone, setCleanupDone] = useState(null)
  const [tcApplied, setTcApplied] = useState({}) // { champId: resultData }
  const [tcBusy, setTcBusy] = useState(null)

  // Determine TC eligibility synchronously from form data / existing meet info
  const isTunNational = (m) => {
    if (!m.result?.championship_id) return false
    // Imported into an existing meet — check existing meet's classification + country
    if (m.existingChampId) {
      const existing = existingMeets.find((e) => String(e.id) === String(m.existingChampId))
      if (existing) {
        return existing.classification_name === 'National' && existing.country_detail?.code === 'TUN'
      }
    }
    // New meet created from form — check form fields
    const classObj = classifications.find((c) => String(c.id) === String(m.champForm?.classification))
    const countryObj = countries.find((c) => String(c.id) === String(m.champForm?.country))
    return classObj?.name === 'National' && countryObj?.code === 'TUN'
  }

  const openCleanup = async (champId) => {
    setCleanupChampId(champId)
    setCleanupLoading(true)
    try {
      const res = await getResultsBySwimmer(champId)
      const data = res.data
      setSwimmers(data)
      // Pre-select non-Arab swimmers for deletion
      const nonArab = new Set(data.filter((s) => !s.is_arab).map((s) => s.swimmer_id))
      setSelected(nonArab)
    } catch { setSwimmers([]) }
    setCleanupLoading(false)
  }

  const toggleSwimmer = (id) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const selectAllNonArab = () => {
    setSelected(new Set(swimmers.filter((s) => !s.is_arab).map((s) => s.swimmer_id)))
  }

  const deselectAll = () => setSelected(new Set())

  const handleDelete = async () => {
    if (!selected.size) return
    if (!window.confirm(`Delete results for ${selected.size} swimmer(s)? This cannot be undone.`)) return
    setCleanupLoading(true)
    try {
      const res = await bulkDeleteResults(cleanupChampId, [...selected])
      setCleanupDone(res.data)
      // Refresh swimmer list
      const updated = await getResultsBySwimmer(cleanupChampId)
      setSwimmers(updated.data)
      setSelected(new Set())
    } catch { /* error handled by API interceptor */ }
    setCleanupLoading(false)
  }

  return (
    <div>
      {meetTabs}
      {meets.map((m, i) => (meets.length === 1 || i === active) && (
        <div
          key={m.importId}
          style={{
            border: `1px solid ${m.result ? 'var(--asw-fast)' : 'var(--asw-slow)'}`,
            padding: 32, textAlign: 'center', marginBottom: 16,
          }}
        >
          {m.result ? (
            <>
              {/* Peak-End Rule: a clear finish, and the natural next step — look at the meet */}
              <div style={{ maxWidth: 640, margin: '0 auto 18px', textAlign: 'left' }}>
                <Done title={`Import complete — ${m.result.championship_name}`}>
                  {(m.result.created_results ?? 0).toLocaleString('en-US')} results saved.
                  {m.result.championship_id && (
                    <div style={{ marginTop: 10 }}>
                      <Link className="btn btn-secondary" style={{ textDecoration: 'none' }} to={`/meets/${m.result.championship_id}`} target="_blank" rel="noreferrer">View the meet page ↗</Link>
                    </div>
                  )}
                </Done>
              </div>
              <div style={{ maxWidth: 640, margin: '0 auto 20px' }}>
                <StatCells items={[
                  [m.result.created_results, 'Results created'],
                  [m.result.created_swimmers, 'New swimmers'],
                  [m.result.matched_swimmers, 'Matched swimmers'],
                  [m.result.skipped_results, 'Skipped (duplicates)'],
                ]} />
              </div>

              {m.result.skipped_details && m.result.skipped_details.length > 0 && (
                <details style={{ textAlign: 'left', maxWidth: 640, margin: '0 auto 16px' }}>
                  <summary className="micro" style={{ cursor: 'pointer' }}>
                    View {m.result.skipped_details.length} skipped result{m.result.skipped_details.length !== 1 ? 's' : ''}
                  </summary>
                  <div style={{ marginTop: 8, border: '1px solid var(--color-divider)' }}>
                    <table className="table" style={{ fontSize: 12 }}>
                      <thead>
                        <tr>
                          <th>Swimmer</th>
                          <th>Event</th>
                          <th>Round</th>
                          <th>Reason</th>
                        </tr>
                      </thead>
                      <tbody>
                        {m.result.skipped_details.map((s, j) => (
                          <tr key={j}>
                            <td style={{ fontWeight: 600 }}>{s.swimmer}</td>
                            <td>{s.event}</td>
                            <td>{s.round || '—'}</td>
                            <td className="text-muted">{s.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </details>
              )}

              {/* Day-by-day program: which events were swum on each day */}
              {m.result.championship_id && (
                <div style={{ textAlign: 'left', maxWidth: 760, margin: '0 auto 16px' }}>
                  <MeetProgramEditor champId={m.result.championship_id} />
                </div>
              )}

              {/* Action buttons row */}
              <div style={{ display: 'flex', gap: 12, justifyContent: 'center', flexWrap: 'wrap', marginTop: 8 }}>
                {m.result.championship_id && cleanupChampId !== m.result.championship_id && (
                  <button
                    type="button" className="btn btn-secondary"
                    onClick={() => openCleanup(m.result.championship_id)}
                  >
                    Clean up results (remove non-Arab swimmers)
                  </button>
                )}

                {/* TC button for Tunisian National meets */}
                {m.result.championship_id && isTunNational(m) && !tcApplied[m.result.championship_id] && (
                  <button
                    // Von Restorff: the one solid primary on this step is the closing action below
                    type="button" className="btn btn-secondary"
                    disabled={tcBusy === m.result.championship_id}
                    onClick={async () => {
                      if (!window.confirm('Apply TC rules?\n\n• No medals for Final B (only Final A)\n• Open podium across all categories (fastest 3 overall)\n• Relays unaffected\n\nMedals will be recomputed.')) return
                      setTcBusy(m.result.championship_id)
                      try {
                        const res = await applyTC(m.result.championship_id)
                        setTcApplied((prev) => ({ ...prev, [m.result.championship_id]: res.data }))
                      } catch { notify('Failed to apply TC rules') }
                      setTcBusy(null)
                    }}
                  >
                    {tcBusy === m.result.championship_id ? 'Applying…' : 'Apply TC rules'}
                  </button>
                )}
                {tcApplied[m.result.championship_id] && (
                  <span className="tag tag-accent" style={{ alignSelf: 'center' }}>
                    TC applied — {tcApplied[m.result.championship_id].medals_awarded} medals
                  </span>
                )}
              </div>

              {/* Cleanup panel */}
              {cleanupChampId === m.result.championship_id && (
                <div style={{ textAlign: 'left', maxWidth: 760, margin: '16px auto 0' }}>
                  {cleanupDone && (
                    <div role="status" style={{ border: '1px solid var(--asw-fast)', color: 'var(--asw-fast)', padding: '10px 12px', fontSize: 13, marginBottom: 12 }}>
                      Deleted {cleanupDone.deleted_results} results and {cleanupDone.deleted_orphan_swimmers} orphan swimmers.
                    </div>
                  )}
                  <div style={{ border: '1px solid var(--color-divider)' }}>
                    <div className="hair-b" style={{ padding: '10px 16px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', background: 'var(--color-surface)' }}>
                      <span className="kicker">Select swimmers to remove</span>
                      <div style={{ display: 'flex', gap: 12 }}>
                        <button type="button" className="btn btn-ghost" style={{ fontSize: 12 }} onClick={selectAllNonArab}>Select non-Arab</button>
                        <button type="button" className="btn btn-ghost" style={{ fontSize: 12 }} onClick={deselectAll}>Deselect all</button>
                      </div>
                    </div>
                    {cleanupLoading ? (
                      <Loading label="Loading swimmers" />
                    ) : swimmers.length === 0 ? (
                      <Empty label="No swimmers to show for this meet" hint="The list could not be loaded, or every result is already removed." />
                    ) : (
                      <div className="table-scroll" style={{ maxHeight: 400, overflowY: 'auto' }}>
                        <table className="table">
                          <thead>
                            <tr>
                              <th style={{ width: 32 }}><span className="sr-only">Select</span></th>
                              <th>Swimmer</th>
                              <th>Nationality</th>
                              <th>Region</th>
                              <th className="num">Results</th>
                            </tr>
                          </thead>
                          <tbody>
                            {swimmers.map((s) => (
                              <tr key={s.swimmer_id} style={selected.has(s.swimmer_id) ? { background: 'color-mix(in srgb, var(--asw-slow) 8%, transparent)' } : undefined}>
                                <td>
                                  <input type="checkbox" aria-label={`Select ${s.name} for removal`} checked={selected.has(s.swimmer_id)}
                                    onChange={() => toggleSwimmer(s.swimmer_id)} />
                                </td>
                                <td style={{ fontWeight: 600 }}>{s.name}</td>
                                <td>{s.nationality} ({s.nationality_code})</td>
                                <td>
                                  <span className={s.is_arab ? 'tag' : 'tag tag-neutral'}
                                    style={s.is_arab ? { border: '1px solid var(--asw-fast)', color: 'var(--asw-fast)' } : undefined}>
                                    {s.region}
                                  </span>
                                </td>
                                <td className="num asw-num">{s.results_count}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                    {selected.size > 0 && (
                      <div className="rule-t" style={{ padding: '12px 16px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                        <span style={{ fontSize: 13, color: 'var(--asw-slow)' }}>
                          {selected.size} swimmer{selected.size !== 1 ? 's' : ''} selected for removal
                        </span>
                        <button
                          type="button" className="btn"
                          style={{ background: 'var(--asw-slow)', color: '#fff' }}
                          onClick={handleDelete} disabled={cleanupLoading}
                        >
                          {cleanupLoading ? 'Deleting…' : 'Delete selected results'}
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </>
          ) : (
            <>
              <div className="kicker" role="alert" style={{ color: 'var(--asw-slow)', marginBottom: 8 }}>
                Import failed: {m.champForm.name || m.fileName}
              </div>
              <p style={{ fontSize: 13, color: 'var(--asw-slow)', marginBottom: 8 }}>{m.confirmError || 'The server did not say why.'}</p>
              <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginBottom: 8 }}>Nothing from this file was saved. Start again with "Import another file" below, or check History.</p>
            </>
          )}
        </div>
      ))}
      <div style={{ textAlign: 'center', display: 'flex', gap: 12, justifyContent: 'center' }}>
        {backToMeetId && (
          <Link className="btn btn-primary" to={`/meets/${backToMeetId}`}>
            Back to live meet
          </Link>
        )}
        <button type="button" className={backToMeetId ? 'btn btn-secondary' : 'btn btn-primary'} onClick={resetAll}>
          Import another file
        </button>
      </div>
    </div>
  )
}

function DuplicatesTab() {
  const [pairs, setPairs] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [merging, setMerging] = useState(null) // index being merged

  const load = () => {
    setLoading(true)
    setError('')
    getDuplicates()
      .then((res) => setPairs(res.data || []))
      .catch(() => setError('Failed to load duplicates'))
      .finally(() => setLoading(false))
  }

  useEffect(load, [])

  const handleMerge = async (idx, keep, remove) => {
    if (!window.confirm(`Merge "${remove.name}" into "${keep.name}"? All results move to "${keep.name}" and "${remove.name}" is deleted. This cannot be undone.`)) return
    setMerging(idx)
    setError('')
    setMessage('')
    try {
      const res = await mergeSwimmers(keep.id, remove.id)
      setMessage(res.data?.message || `Merged "${remove.name}" into "${keep.name}"`)
      setPairs((prev) => prev.filter((_, i) => i !== idx))
    } catch (err) {
      setError(err.response?.data?.error || 'Failed to merge swimmers')
    } finally {
      setMerging(null)
    }
  }

  if (loading) return <Loading label="Scanning for duplicate swimmers" />

  return (
    <div>
      <div className="sect-head">
        <h4>Potential Duplicate Swimmers</h4>
        <button type="button" className="btn btn-secondary" onClick={load}>Rescan</button>
      </div>
      {message && <div role="status" style={successBox}>{message}</div>}
      {error && <div role="alert" style={errorBox}>{error}</div>}
      {pairs.length === 0 ? (
        // a failed scan shows only the error above, not a false "none found"
        error ? null : <Empty label="No potential duplicates found" hint="Press Rescan after new imports to check again." />
      ) : (
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>Swimmer A</th>
                <th>Swimmer B</th>
                <th className="num">Similarity</th>
                <th>Merge</th>
              </tr>
            </thead>
            <tbody>
              {pairs.map((p, i) => (
                <tr key={`${p.swimmer1.id}-${p.swimmer2.id}`}>
                  <td>
                    <div style={{ fontWeight: 600 }}>{p.swimmer1.name}</div>
                    <div className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>
                      {p.swimmer1.nationality} · b. {p.swimmer1.date_of_birth}
                    </div>
                  </td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{p.swimmer2.name}</div>
                    <div className="micro" style={{ textTransform: 'none', letterSpacing: 0 }}>
                      {p.swimmer2.nationality} · b. {p.swimmer2.date_of_birth}
                    </div>
                  </td>
                  <td className="num asw-num" style={{ fontWeight: 700 }}>{p.similarity}%</td>
                  <td>
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                      <button
                        type="button" className="btn btn-secondary" style={{ fontSize: 12 }}
                        disabled={merging === i}
                        aria-label={`Keep ${p.swimmer1.name} and merge ${p.swimmer2.name} into it`}
                        onClick={() => handleMerge(i, p.swimmer1, p.swimmer2)}
                      >
                        {merging === i ? 'Merging…' : '← Keep A'}
                      </button>
                      <button
                        type="button" className="btn btn-secondary" style={{ fontSize: 12 }}
                        disabled={merging === i}
                        aria-label={`Keep ${p.swimmer2.name} and merge ${p.swimmer1.name} into it`}
                        onClick={() => handleMerge(i, p.swimmer2, p.swimmer1)}
                      >
                        {merging === i ? 'Merging…' : 'Keep B →'}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function SaudiScrapePanel() {
  const [jobs, setJobs] = useState([])
  const [loading, setLoading] = useState(true)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState('')

  const load = () =>
    getSaudiScrapeJobs().then((res) => setJobs(res.data || [])).catch(() => {})

  useEffect(() => { load().finally(() => setLoading(false)) }, [])

  useEffect(() => {
    if (!jobs.some((j) => j.status === 'pending' || j.status === 'running')) return
    const t = setInterval(load, 4000)
    return () => clearInterval(t)
  }, [jobs])

  const handleStart = async () => {
    setStarting(true)
    setError('')
    try {
      await startSaudiScrape()
      await load()
    } catch (err) {
      setError(err.response?.data?.error || 'Failed to start Saudi scrape')
    }
    setStarting(false)
  }

  const handleDelete = async (job) => {
    if (!window.confirm('Remove this scrape from the list?')) return
    setError('')
    try {
      await deleteSaudiScrapeJob(job.id)
      await load()
    } catch (err) {
      setError(err.response?.data?.error || 'Failed to delete the scrape')
    }
  }

  const handleDownload = async (job) => {
    setError('')
    try {
      const res = await downloadSaudiScrape(job.id)
      const blobUrl = URL.createObjectURL(res.data)
      const a = document.createElement('a')
      a.href = blobUrl
      a.download = 'saudi_new_meets.xlsx'
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(blobUrl)
    } catch {
      setError('Failed to download the file')
    }
  }

  const running = jobs.some((j) => j.status === 'pending' || j.status === 'running')

  return (
    <div style={{ marginBottom: 32 }}>
      <div className="sect-head">
        <h4>Scrape SSF</h4>
        <span className="micro">All SSF meets newer than our latest Saudi national meet → standard Excel</span>
      </div>
      {error && <div role="alert" style={errorBox}>{error}</div>}

      <div style={{ border: '1px solid var(--color-divider)', padding: 20, marginBottom: 16 }}>
        <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginBottom: 12 }}>
          Finds the latest Saudi national meet already in the database and scrapes
          every newer meet from the Saudi Swimming Federation site into one Excel
          file (Individual + Relay sheets), ready to import via{' '}
          <strong>Import File → Upload Excel</strong>.
        </p>
        <button type="button" className="btn btn-primary" onClick={handleStart}
          disabled={starting || running}>
          {starting || running ? 'Scraping…' : 'Scrape SSF'}
        </button>
      </div>

      {loading ? (
        <Loading label="Loading Saudi scrapes" />
      ) : jobs.length === 0 ? (
        <Empty label="No SSF scrapes yet" hint={'Press "Scrape SSF" above to fetch the newer Saudi meets.'} />
      ) : (
        <div className="table-scroll" style={{ marginBottom: 8 }}>
          <table className="table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Summary</th>
                <th className="num hide-mobile">Meets</th>
                <th className="num">Rows</th>
                <th>Status</th>
                <th><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id}>
                  <td className="asw-num" style={{ whiteSpace: 'nowrap' }}>{formatDate(job.created_at)}</td>
                  <td style={{ fontWeight: 600, maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                    title={job.meet_name}>
                    {job.meet_name || '—'}
                  </td>
                  <td className="num hide-mobile asw-num">{job.total_events || '—'}</td>
                  <td className="num asw-num">{job.total_results || '—'}</td>
                  <td>
                    {job.status === 'done' && (
                      <span className="tag" style={{ background: 'var(--asw-fast)', color: '#fff' }}>Done</span>
                    )}
                    {job.status === 'failed' && (
                      <>
                        <span className="tag" style={{ background: 'var(--color-accent)', color: '#fff' }} title={job.error}>Failed</span>
                        {job.error && (
                          <div className="micro" style={{ textTransform: 'none', letterSpacing: 0, marginTop: 4, maxWidth: 280, whiteSpace: 'normal' }}>
                            {job.error}
                          </div>
                        )}
                      </>
                    )}
                    {(job.status === 'pending' || job.status === 'running') && (
                      <span className="tag tag-neutral">{job.progress || 'Scraping…'}</span>
                    )}
                  </td>
                  <td className="num" style={{ whiteSpace: 'nowrap' }}>
                    {(job.status === 'done' || job.status === 'failed') && job.total_results > 0 && (
                      <button type="button" className="btn btn-ghost" style={{ fontSize: 13 }}
                        onClick={() => handleDownload(job)}>
                        Download{job.status === 'failed' ? ' partial' : ''} Excel
                      </button>
                    )}
                    <button type="button" className="btn btn-ghost" style={{ fontSize: 13, color: 'var(--color-accent)' }}
                      title={(job.status === 'pending' || job.status === 'running')
                        ? 'Stop this scrape and remove it from the list'
                        : 'Remove this scrape from the list'}
                      onClick={() => handleDelete(job)}>
                      {(job.status === 'pending' || job.status === 'running') ? 'Stop & delete' : 'Delete'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function ScrapeTab() {
  const [jobs, setJobs] = useState([])
  // One meet can be split across several links (one per age group); scrape
  // them together and the backend merges + sorts them into one Excel.
  const [links, setLinks] = useState([''])
  const [heatsPdfs, setHeatsPdfs] = useState([])
  const [loading, setLoading] = useState(true)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState('')

  const load = () =>
    getScrapeJobs().then((res) => setJobs(res.data || [])).catch(() => {})

  useEffect(() => {
    load().finally(() => setLoading(false))
  }, [])

  // Poll while a scrape is running
  useEffect(() => {
    if (!jobs.some((j) => j.status === 'pending' || j.status === 'running')) return
    const t = setInterval(load, 4000)
    return () => clearInterval(t)
  }, [jobs])

  const setLinkAt = (i, v) => setLinks((ls) => ls.map((l, j) => (j === i ? v : l)))
  const addLink = () => setLinks((ls) => [...ls, ''])
  const removeLink = (i) => setLinks((ls) => (ls.length > 1 ? ls.filter((_, j) => j !== i) : ls))

  const handleStart = async () => {
    const list = links.map((l) => l.trim()).filter(Boolean)
    if (!list.length) return
    setStarting(true)
    setError('')
    try {
      await startScrape(list, heatsPdfs)
      setLinks([''])
      setHeatsPdfs([])
      await load()
    } catch (err) {
      setError(err.response?.data?.error || 'Failed to start scrape')
    }
    setStarting(false)
  }

  const handleDownload = async (job) => {
    setError('')
    try {
      const res = await downloadScrape(job.id)
      const blobUrl = URL.createObjectURL(res.data)
      const a = document.createElement('a')
      a.href = blobUrl
      const slug = (job.meet_name || 'meet').replace(/[^A-Za-z0-9]+/g, '_').toLowerCase()
      a.download = `${slug}_results.xlsx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(blobUrl)
    } catch {
      setError('Failed to download the file')
    }
  }

  if (loading) return <Loading label="Loading scrapes" />

  return (
    <div>
      <div className="sect-head">
        <h4>Scrape Federation Results</h4>
        <span className="micro">ESF Hy-Tek results pages → clean Excel</span>
      </div>
      {error && <div role="alert" style={errorBox}>{error}</div>}

      <div style={{ border: '1px solid var(--color-divider)', padding: 20, marginBottom: 24 }}>
        <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginBottom: 12 }}>
          Paste the federation results link (e.g.
          <span className="asw-num" style={{ margin: '0 4px' }}>esf-eg.org/images/results/swimming/…/results/</span>)
          and every event will be scraped into one clean Excel file, ready to import
          via <strong>Import File → Upload Excel</strong>. If one meet is split across
          several links (one per age group), add them all — they are merged, de-duplicated
          and sorted into a single file.
        </p>
        <div style={{ display: 'grid', gap: 8 }}>
          {links.map((link, i) => (
            <div key={i} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <input
                type="url"
                inputMode="url"
                className="input"
                aria-label={links.length > 1 ? `Results link ${i + 1}` : 'Federation results link'}
                placeholder="https://www.esf-eg.org/images/results/swimming/…/results/"
                value={link}
                onChange={(e) => setLinkAt(i, e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleStart()}
                style={{ flex: '1 1 320px', minWidth: 0 }}
                disabled={starting}
              />
              {links.length > 1 && (
                <button type="button" className="btn btn-ghost" aria-label={`Remove link ${i + 1}`}
                  onClick={() => removeLink(i)} disabled={starting}
                  style={{ flex: 'none', padding: '0 12px', fontSize: 18, lineHeight: 1 }}>×</button>
              )}
            </div>
          ))}
        </div>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', marginTop: 10 }}>
          <button type="button" className="btn btn-ghost" onClick={addLink} disabled={starting}>
            + Add another link
          </button>
          <button type="button" className="btn btn-primary" onClick={handleStart}
            disabled={starting || !links.some((l) => l.trim())}
            style={{ marginLeft: 'auto' }}>
            {starting ? 'Starting…' : (links.filter((l) => l.trim()).length > 1 ? 'Scrape & merge' : 'Scrape')}
          </button>
        </div>
        <div style={{
          marginTop: 14, padding: 16,
          border: '1px dashed var(--color-divider)', background: 'var(--color-neutral-50, var(--color-neutral-100))',
        }}>
          <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 4 }}>
            Full names from heats PDFs — optional
          </div>
          <p style={{ fontSize: 13, color: 'var(--color-neutral-700)', marginBottom: 10 }}>
            The federation site cuts swimmer names at 15 letters. Attach the meet&apos;s
            heats / meet-program PDFs and the full names will be merged into the
            scraped results, so the downloaded Excel already has complete names.
          </p>
          <label className="btn btn-ghost" style={{ fontSize: 13, opacity: starting ? 0.5 : 1, pointerEvents: starting ? 'none' : 'auto' }}>
            {heatsPdfs.length ? `${heatsPdfs.length} PDF${heatsPdfs.length > 1 ? 's' : ''} attached` : 'Attach heats PDFs'}
            <input type="file" accept=".pdf" multiple className="sr-only" disabled={starting}
              onChange={(e) => setHeatsPdfs(Array.from(e.target.files || []))} />
          </label>
          {heatsPdfs.length > 0 && (
            <button type="button" className="btn btn-ghost" style={{ fontSize: 13, marginLeft: 8 }}
              onClick={() => setHeatsPdfs([])}>
              Clear
            </button>
          )}
        </div>
      </div>

      {jobs.length === 0 ? (
        <Empty label="No scrapes yet" hint="Paste a federation results link above and press Scrape." />
      ) : (
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Meet</th>
                <th className="hide-mobile">Meet dates</th>
                <th className="num hide-mobile">Events</th>
                <th className="num">Results</th>
                <th>Status</th>
                <th><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id}>
                  <td className="asw-num" style={{ whiteSpace: 'nowrap' }}>
                    {formatDate(job.created_at)}
                  </td>
                  <td style={{ fontWeight: 600, maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                    title={job.meet_name || job.url}>
                    {job.meet_name || job.url}
                  </td>
                  <td className="hide-mobile asw-num">{job.date_text || '—'}</td>
                  <td className="num hide-mobile asw-num">{job.total_events || '—'}</td>
                  <td className="num asw-num">{job.total_results || '—'}</td>
                  <td>
                    {job.status === 'done' && (
                      <>
                        <span className="tag" style={{ background: 'var(--asw-fast)', color: '#fff' }}>Done</span>
                        {job.name_stats?.checked > 0 && (
                          <div className="micro" style={{ marginTop: 4 }}
                            title={`${job.name_stats.repaired} repaired · ${job.name_stats.ambiguous} ambiguous · ${job.name_stats.no_match} not in PDFs`}>
                            {job.name_stats.repaired} / {job.name_stats.checked} names fixed
                          </div>
                        )}
                      </>
                    )}
                    {job.status === 'failed' && (
                      <span className="tag" style={{ background: 'var(--color-accent)', color: '#fff' }} title={job.error}>Failed</span>
                    )}
                    {(job.status === 'pending' || job.status === 'running') && (
                      <span className="tag tag-neutral">{job.progress || 'Scraping…'}</span>
                    )}
                  </td>
                  <td className="num">
                    {job.status === 'done' && (
                      <button type="button" className="btn btn-ghost" style={{ fontSize: 13 }}
                        onClick={() => handleDownload(job)}>
                        Download Excel
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function HistoryTab() {
  const [logs, setLogs] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    getImportHistory()
      .then((res) => setLogs(res.data || []))
      .catch(() => setError('Failed to load import history'))
      .finally(() => setLoading(false))
  }, [])

  if (loading) return <Loading label="Loading import history" />

  return (
    <div>
      <div className="sect-head">
        <h4>Import History</h4>
        <span className="micro">Last 50 imports</span>
      </div>
      {error && <div role="alert" style={errorBox}>{error}</div>}
      {logs.length === 0 ? (
        error ? null : <Empty label="No imports yet" hint="Finished imports will be listed here." />
      ) : (
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>Date</th>
                <th>File</th>
                <th className="hide-mobile">Format</th>
                <th>Meet</th>
                <th className="num">Results</th>
                <th className="num hide-mobile">New swimmers</th>
                <th className="num hide-mobile">Matched</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((log) => (
                <tr key={log.id}>
                  <td style={{ whiteSpace: 'nowrap' }}>{formatDate(log.created_at)}</td>
                  <td style={{ fontWeight: 600, maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={log.file_name}>
                    {log.file_name}
                  </td>
                  <td className="hide-mobile">
                    <span className="tag tag-neutral">{log.source_format || log.file_type || '—'}</span>
                  </td>
                  <td>{log.meet_name || '—'}</td>
                  <td className="num asw-num">{log.created_results ?? log.total_results ?? '—'}</td>
                  <td className="num asw-num hide-mobile">{log.created_swimmers ?? '—'}</td>
                  <td className="num asw-num hide-mobile">{log.matched_swimmers ?? '—'}</td>
                  <td>
                    <span
                      className="tag"
                      style={{
                        border: `1px solid ${log.status === 'SUCCESS' || log.status === 'success' ? 'var(--asw-fast)' : log.status === 'FAILED' || log.status === 'failed' ? 'var(--asw-slow)' : 'var(--color-divider)'}`,
                        color: log.status === 'SUCCESS' || log.status === 'success' ? 'var(--asw-fast)' : log.status === 'FAILED' || log.status === 'failed' ? 'var(--asw-slow)' : 'var(--color-neutral-700)',
                      }}
                      title={log.error_message || undefined}
                    >
                      {log.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// Pull every recognizable date out of a header string (handles ISO, DD/MM/YYYY,
// DD-MM-YYYY, DD.MM.YYYY and ranges like "12/05/2026 to 15/05/2026" or
// "2026-05-12 - 2026-05-15"). Returns YYYY-MM-DD strings in order of appearance.
function _extractDatesForInput(dateStr) {
  if (!dateStr) return []
  const s = String(dateStr).trim()
  const iso = s.match(/\d{4}-\d{2}-\d{2}/g)
  if (iso) return iso
  const out = []
  const re = /(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})/g
  let m
  while ((m = re.exec(s))) {
    let d = Number(m[1]); let mo = Number(m[2])
    // Default DD/MM; swap for US MM/DD headers when DD/MM is impossible
    if (mo > 12 && d <= 12) { const t = d; d = mo; mo = t }
    if (mo >= 1 && mo <= 12 && d >= 1 && d <= 31) {
      out.push(`${m[3]}-${String(mo).padStart(2, '0')}-${String(d).padStart(2, '0')}`)
    }
  }
  return out
}
