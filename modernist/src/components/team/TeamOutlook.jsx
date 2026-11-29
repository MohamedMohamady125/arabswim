/* Club / academy profile: the two forward- and backward-looking tabs.
   Prediction: what the next meet and the next season look like for THIS squad.
   Progression: how the squad's level has moved season by season. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../../api/client'
import { Loading, Empty, Seg } from '../ui'
import { formatDate, formatTime, poolLabel } from '../../utils'

const STROKES = [
  { value: '', label: 'All strokes' },
  { value: 'Freestyle', label: 'Free' },
  { value: 'Backstroke', label: 'Back' },
  { value: 'Breaststroke', label: 'Breast' },
  { value: 'Butterfly', label: 'Fly' },
  { value: 'Individual Medley', label: 'IM' },
]
const POOLS = [{ value: 'LCM', label: poolLabel('LCM') }, { value: 'SCM', label: poolLabel('SCM') }]
const GENDERS = [{ value: 'M', label: 'Men' }, { value: 'F', label: 'Women' }]
const TREND = {
  improving: { label: 'Improving', color: 'var(--asw-fast)' },
  steady: { label: 'Steady', color: 'var(--color-neutral-500)' },
  declining: { label: 'At risk', color: 'var(--asw-slow)' },
}
const signed = (cs) => `${cs <= 0 ? '−' : '+'}${formatTime(Math.abs(cs))}`
const pct = (v) => `${v <= 0 ? '−' : '+'}${Math.abs(v).toFixed(1)}%`

/* The width of a box, kept current: charts are drawn in real pixels so
   their text never scales with the page. */
function useWidth() {
  const ref = useRef(null)
  const [w, setW] = useState(0)
  useEffect(() => {
    if (!ref.current) return undefined
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)))
    ro.observe(ref.current)
    return () => ro.disconnect()
  }, [])
  return [ref, w]
}

/* Seasonal bests then the projection, as one small line. Faster is up. */
function Spark({ seasons, predicted, color }) {
  const vals = [...seasons.map((s) => s.best_cs), predicted]
  const lo = Math.min(...vals), hi = Math.max(...vals)
  const W = 84, H = 26, pad = 4
  const x = (i) => pad + (i * (W - pad * 2)) / Math.max(1, vals.length - 1)
  const y = (v) => (hi === lo ? H / 2 : pad + ((v - lo) / (hi - lo)) * (H - pad * 2))
  const known = seasons.map((s, i) => `${x(i)},${y(s.best_cs)}`).join(' ')
  const last = seasons.length - 1
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} aria-hidden="true" className="to-spark">
      <polyline points={known} fill="none" stroke="var(--color-accent-800)" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" />
      <line x1={x(last)} y1={y(seasons[last].best_cs)} x2={x(last + 1)} y2={y(predicted)} stroke={color} strokeWidth="1.6" strokeDasharray="3 3" />
      <circle cx={x(last + 1)} cy={y(predicted)} r="3" fill={color} />
    </svg>
  )
}

function Tile({ value, label, sub }) {
  return (
    <div className="to-tile">
      <div className="to-tile-value asw-num">{value}</div>
      <div className="to-tile-label">{label}</div>
      {sub ? <div className="to-tile-sub">{sub}</div> : null}
    </div>
  )
}

/* ─────────────────────────────── Prediction ─────────────────────────────── */

export function PredictionTab({ id, teamName, basePath = '/teams' }) {
  const [pool, setPool] = useState('LCM')
  const [data, setData] = useState(null)
  // a short-course-only squad would land on an empty default: fall back once
  const [autoPool, setAutoPool] = useState(true)
  const [gender, setGender] = useState('')
  const [stroke, setStroke] = useState('')
  const [trend, setTrend] = useState('')
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(20)

  useEffect(() => {
    let alive = true
    setData(null)
    api.get(`${basePath}/${id}/prediction/`, { params: { pool } })
      .then((res) => {
        if (!alive) return
        if (autoPool && pool === 'LCM' && !(res.data?.items || []).length) { setAutoPool(false); setPool('SCM'); return }
        setData(res.data)
      })
      .catch(() => { if (alive) setData({ items: [] }) })
    return () => { alive = false }
  }, [id, pool]) // eslint-disable-line react-hooks/exhaustive-deps

  const items = data?.items || []
  const sum = data?.summary
  const meets = data?.next_meets || []

  // the swims that would move the squad most: biggest projected gain in points
  const breakthroughs = useMemo(() => {
    const seen = new Set()
    return [...items]
      .filter((p) => p.trend === 'improving' && p.predicted_points)
      .sort((a, b) => (b.predicted_points - b.current_points) - (a.predicted_points - a.current_points))
      .filter((p) => (seen.has(p.swimmer_id) ? false : seen.add(p.swimmer_id)))
      .slice(0, 4)
  }, [items])
  const threats = useMemo(() => items.filter((p) => p.beats_club_record)
    .sort((a, b) => (a.predicted_cs - a.club_record_cs) / a.club_record_cs - (b.predicted_cs - b.club_record_cs) / b.club_record_cs)
    .slice(0, 8), [items])
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return items.filter((p) => (!gender || p.sex === gender) && (!stroke || p.stroke === stroke)
      && (!trend || p.trend === trend) && (!needle || p.swimmer_name.toLowerCase().includes(needle)))
  }, [items, gender, stroke, trend, q])
  useEffect(() => { setLimit(20) }, [gender, stroke, trend, q, pool])

  const strokeMax = Math.max(1, ...(sum?.by_stroke || []).map((b) => Math.abs(b.avg_pct)))

  return (
    <div className="pad-lg to">
      <div className="to-top">
        <div>
          <h2 className="to-h1">Squad outlook</h2>
          <p className="to-lede">What the next meet and the {sum?.target_year || 'next'} season look like for {teamName || 'this squad'}, from every swimmer&apos;s own results.</p>
        </div>
        <Seg options={POOLS} value={pool} onChange={(v) => { setAutoPool(false); setPool(v) }} />
      </div>

      {data === null ? <Loading label="Building the outlook" /> : (
        <>
          {/* Next meets — Peak-End: the nearest race day is what a coach opens this for */}
          {meets.map((m) => (
            <section key={m.id} className="to-meet">
              <div className="to-meet-head">
                <div>
                  <div className="to-kicker">Next meet</div>
                  <Link className="to-meet-name" to={`/meets/${m.id}`}>{m.name}</Link>
                  <div className="to-meet-meta">{formatDate(m.date)}{m.location ? ` · ${m.location}` : ''} · {poolLabel(m.pool)}</div>
                </div>
                <div className="to-meet-figs">
                  <div><span className="asw-num">{m.expected_total}</span><small>expected medals</small></div>
                  <div><span className="asw-num">{m.gold_favourites}</span><small>gold favourites</small></div>
                  <div><span className="asw-num">{m.medal_chances}</span><small>medal chances</small></div>
                </div>
              </div>
              <div className="to-meet-split asw-num" aria-label="Expected medals by colour">
                <span style={{ color: 'var(--asw-gold)' }}>{m.expected.gold} gold</span>
                <span style={{ color: 'var(--asw-silver)' }}>{m.expected.silver} silver</span>
                <span style={{ color: 'var(--asw-bronze)' }}>{m.expected.bronze} bronze</span>
              </div>
              <div className="to-chances">
                {m.chances.map((c, i) => (
                  <div key={i} className="to-chance">
                    <div className="to-chance-who">
                      {c.swimmer_id ? <Link to={`/swimmers/${c.swimmer_id}`}>{c.name}</Link> : c.name}
                      <span>{c.event}{c.age_group ? ` · ${c.age_group}` : ''} · {c.gender === 'F' ? 'Women' : c.gender === 'M' ? 'Men' : 'Mixed'}</span>
                    </div>
                    <span className="to-chance-seed asw-time">{c.seed}</span>
                    <div className="to-chance-bar" title={`${c.p_medal}% chance of a medal`}>
                      <i style={{ width: `${Math.min(100, c.p_medal)}%` }} />
                    </div>
                    <span className="to-chance-p asw-num">{Math.round(c.p_medal)}%</span>
                  </div>
                ))}
              </div>
              <Link className="to-link" to="/predictions">Full meet predictions →</Link>
            </section>
          ))}

          {items.length === 0 ? (
            <Empty label="Not enough seasons to project yet" hint="A projection needs best times from more than one season. Try the other pool." />
          ) : (
            <>
              <div className="to-tiles">
                <Tile value={sum.swimmers} label="Swimmers projected" sub={`${sum.projections} events between them`} />
                <Tile value={`${Math.round((sum.improving / sum.projections) * 100)}%`} label="Of events improving" sub={`${sum.swimmers_improving} swimmers on the way up`} />
                <Tile value={`${sum.avg_gain_pct.toFixed(1)}%`} label="Average projected gain" sub="across the improving events" />
                <Tile value={sum.record_threats} label="Club records under threat" sub={`projected for ${sum.target_year}`} />
              </div>

              <div className="to-grid">
                <section className="to-card to-span7">
                  <h3 className="to-h2">Breakthrough watch</h3>
                  <p className="to-note">The swimmers whose next season would add the most World Aquatics points.</p>
                  <div className="to-breaks">
                    {breakthroughs.map((p) => (
                      <div key={`${p.swimmer_id}-${p.event_id}`} className="to-break">
                        <div className="to-break-top">
                          <Link to={`/swimmers/${p.swimmer_id}`}>{p.swimmer_name}</Link>
                          <span className="to-gain asw-num">+{p.predicted_points - p.current_points} pts</span>
                        </div>
                        <div className="to-break-ev">{p.event_name}{p.age ? ` · age ${p.age}` : ''}</div>
                        <div className="to-break-times">
                          <span><small>Now</small><b className="asw-time">{p.current_best}</b></span>
                          <Spark seasons={p.seasons} predicted={p.predicted_cs} color="var(--asw-fast)" />
                          <span><small>{p.target_year}</small><b className="asw-time" style={{ color: 'var(--asw-fast)' }}>{p.predicted}</b></span>
                        </div>
                      </div>
                    ))}
                  </div>
                </section>

                <section className="to-card to-span5">
                  <h3 className="to-h2">Where the squad is moving</h3>
                  <p className="to-note">Average projected change by stroke. Longer is faster.</p>
                  {(sum.by_stroke || []).map((b) => (
                    <div key={b.stroke} className="to-stroke">
                      <span className="to-stroke-name">{b.stroke}</span>
                      <div className="to-stroke-bar"><i style={{ width: `${(Math.abs(b.avg_pct) / strokeMax) * 100}%`, background: b.avg_pct <= 0 ? 'var(--asw-fast)' : 'var(--asw-slow)' }} /></div>
                      <span className="to-stroke-v asw-num">{pct(b.avg_pct)}</span>
                    </div>
                  ))}
                </section>

                {threats.length > 0 && (
                  <section className="to-card to-span12">
                    <h3 className="to-h2">Club records under threat</h3>
                    <p className="to-note">Projected times that would go under the standing club record.</p>
                    <div className="to-threats">
                      {threats.map((p) => (
                        <div key={`${p.swimmer_id}-${p.event_id}`} className="to-threat">
                          <div className="to-threat-ev">{p.event_name}<span>{p.sex === 'F' ? 'Women' : 'Men'}</span></div>
                          <div className="to-threat-row">
                            <span><small>Record</small><b className="asw-time">{p.club_record}</b><em>{p.club_record_holder}</em></span>
                            <span><small>Projected</small><b className="asw-time" style={{ color: 'var(--asw-fast)' }}>{p.predicted}</b>
                              <em><Link to={`/swimmers/${p.swimmer_id}`}>{p.swimmer_name}</Link></em></span>
                            <span className="to-threat-m asw-num">{signed(p.predicted_cs - p.club_record_cs)}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>
                )}
              </div>

              <section className="to-card">
                <div className="to-table-head">
                  <h3 className="to-h2">Every projection</h3>
                  <div className="to-filters">
                    <input className="input" type="search" placeholder="Find a swimmer" aria-label="Find a swimmer" value={q} onChange={(e) => setQ(e.target.value)} />
                    <Seg options={[{ value: '', label: 'All' }, ...GENDERS]} value={gender} onChange={setGender} />
                    <select className="select" aria-label="Stroke" value={stroke} onChange={(e) => setStroke(e.target.value)}>
                      {STROKES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                    </select>
                    <select className="select" aria-label="Trend" value={trend} onChange={(e) => setTrend(e.target.value)}>
                      <option value="">Any trend</option>
                      {Object.entries(TREND).map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}
                    </select>
                  </div>
                </div>
                {rows.length === 0 ? <Empty label="No projection matches these filters" /> : (
                  <div className="to-table-wrap">
                    <table className="to-table">
                      <thead>
                        <tr><th>Swimmer</th><th>Event</th><th className="to-c">Seasons</th><th className="to-r">Now</th><th className="to-r">{sum.target_year}</th><th className="to-r">Change</th><th className="to-r">Points</th><th>Trend</th></tr>
                      </thead>
                      <tbody>
                        {rows.slice(0, limit).map((p) => {
                          const t = TREND[p.trend] || TREND.steady
                          return (
                            <tr key={`${p.swimmer_id}-${p.event_id}`}>
                              <td><Link to={`/swimmers/${p.swimmer_id}`}>{p.swimmer_name}</Link>{p.age ? <span className="to-age asw-num">{p.age}</span> : null}</td>
                              <td>{p.event_name}</td>
                              <td className="to-c"><Spark seasons={p.seasons} predicted={p.predicted_cs} color={t.color} /></td>
                              <td className="to-r asw-time">{p.current_best}</td>
                              <td className="to-r asw-time" style={{ fontWeight: 800 }}>{p.predicted}</td>
                              <td className="to-r asw-num" style={{ color: t.color, fontWeight: 700 }}>{signed(p.delta_cs)}<span className="to-pct">{pct(p.delta_pct)}</span></td>
                              <td className="to-r asw-num">{p.current_points} → <b>{p.predicted_points}</b></td>
                              <td><span className="to-trend" style={{ color: t.color }}><i style={{ background: t.color }} />{t.label}</span></td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
                {rows.length > limit && (
                  <button type="button" className="btn btn-secondary to-more" onClick={() => setLimit((n) => n + 30)}>Show more</button>
                )}
              </section>

              <p className="to-method">How this is worked out: each swimmer&apos;s best time per season in an event is fitted with a straight line over their last four seasons and carried one season forward, never by more than 8%. Meet outlooks come from the site&apos;s medal predictions. A forecast, not a promise.</p>
            </>
          )}
        </>
      )}
    </div>
  )
}

/* ─────────────────────────────── Progression ────────────────────────────── */

function LevelChart({ squad }) {
  const [ref, w] = useWidth()
  const H = 300, padL = 52, padR = 28, padT = 28, padB = 40
  const series = [
    { key: 'best_points', label: 'Best swim of the season', color: 'var(--color-accent-400)' },
    { key: 'avg_points', label: 'Squad average (each swimmer’s best)', color: 'var(--color-accent-800)' },
  ]
  const all = squad.flatMap((s) => [s.avg_points, s.best_points]).filter((v) => v > 0)
  const lo = Math.floor((Math.min(...all) - 30) / 50) * 50
  const hi = Math.ceil((Math.max(...all) + 30) / 50) * 50
  const x = (i) => (squad.length === 1 ? padL + (w - padL - padR) / 2 : padL + (i * (w - padL - padR)) / (squad.length - 1))
  const y = (v) => padT + ((hi - v) / (hi - lo)) * (H - padT - padB)
  const ticks = []
  for (let v = lo; v <= hi; v += (hi - lo) / 4) ticks.push(Math.round(v))
  return (
    <div ref={ref} className="to-chart">
      <div className="to-legend">
        {series.map((s) => <span key={s.key}><i style={{ background: s.color }} />{s.label}</span>)}
      </div>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="World Aquatics points by season">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={padL} x2={w - padR} y1={y(t)} y2={y(t)} stroke="var(--color-neutral-300)" strokeWidth="1" />
              <text x={padL - 10} y={y(t) + 4} textAnchor="end" className="to-axis">{t}</text>
            </g>
          ))}
          {squad.map((s, i) => <text key={s.year} x={x(i)} y={H - 12} textAnchor="middle" className="to-axis to-axis-x">{s.year}</text>)}
          {series.map((se) => (
            <g key={se.key}>
              <polyline fill="none" stroke={se.color} strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round"
                points={squad.map((s, i) => `${x(i)},${y(s[se.key])}`).join(' ')} />
              {squad.map((s, i) => (
                <g key={s.year}>
                  <circle cx={x(i)} cy={y(s[se.key])} r="4.5" fill="var(--color-surface)" stroke={se.color} strokeWidth="2.5" />
                  <text x={x(i)} y={y(s[se.key]) - 12} textAnchor="middle" className="to-val">{s[se.key]}</text>
                </g>
              ))}
            </g>
          ))}
        </svg>
      )}
    </div>
  )
}

export function ProgressionTab({ id, teamName, basePath = '/teams' }) {
  const [pool, setPool] = useState('LCM')
  const [gender, setGender] = useState('M')
  const [stroke, setStroke] = useState('')
  const [data, setData] = useState(null)
  const [auto, setAuto] = useState(true)

  useEffect(() => {
    let alive = true
    setData(null)
    api.get(`${basePath}/${id}/season-progression/`, { params: { pool, gender } })
      .then((r) => {
        if (!alive) return
        // nothing in the default view: try the other pool once
        if (auto && pool === 'LCM' && !(r.data?.events || []).length) { setAuto(false); setPool('SCM'); return }
        setData(r.data)
      })
      .catch(() => alive && setData({ seasons: [], squad: [], events: [] }))
    return () => { alive = false }
  }, [id, pool, gender]) // eslint-disable-line react-hooks/exhaustive-deps

  // a season with one or two racers says nothing about the squad's level
  const squad = useMemo(() => {
    const all = data?.squad || []
    const real = all.filter((x) => x.swimmers >= 3)
    return real.length ? real : all
  }, [data])
  const seasons = data?.seasons || []
  const events = useMemo(() => (data?.events || []).filter((e) => !stroke || e.stroke === stroke), [data, stroke])
  const last = squad[squad.length - 1]
  const prev = squad[squad.length - 2]
  const faster = (data?.events || []).filter((e) => {
    const a = last && e.seasons[last.year], b = prev && e.seasons[prev.year]
    return a && b && a.cs < b.cs
  }).length
  const both = (data?.events || []).filter((e) => last && prev && e.seasons[last.year] && e.seasons[prev.year]).length
  const records = (data?.events || []).filter((e) => last && e.record_year === last.year).length
  const shown = seasons.slice(-5)

  return (
    <div className="pad-lg to">
      <div className="to-top">
        <div>
          <h2 className="to-h1">Squad progression</h2>
          <p className="to-lede">How {teamName || 'the squad'} has moved season by season: the level of the whole group, then the club&apos;s best time in every event.</p>
        </div>
        <div className="to-top-ctl">
          <Seg options={GENDERS} value={gender} onChange={setGender} />
          <Seg options={POOLS} value={pool} onChange={(v) => { setAuto(false); setPool(v) }} />
        </div>
      </div>

      {data === null ? <Loading label="Loading the seasons" /> : squad.length === 0 ? (
        <Empty label="No results in this pool yet" hint="Try the other pool, or the other squad." />
      ) : (
        <>
          <div className="to-tiles">
            <Tile value={last.avg_points} label={`Squad average, ${last.year}`}
              sub={prev ? `${last.avg_points - prev.avg_points >= 0 ? '+' : '−'}${Math.abs(last.avg_points - prev.avg_points)} points on ${prev.year}` : 'World Aquatics points'} />
            <Tile value={last.best_points} label={`Best swim, ${last.year}`} sub={`${last.best_swimmer} · ${last.best_event}`} />
            <Tile value={prev ? `${faster} of ${both}` : '—'} label="Events faster than last season" sub={prev ? `club best, ${last.year} against ${prev.year}` : 'needs two seasons'} />
            <Tile value={records} label={`Club bests set in ${last.year}`} sub={`${last.swimmers} swimmers raced`} />
          </div>

          <section className="to-card">
            <h3 className="to-h2">Squad level by season</h3>
            <p className="to-note">World Aquatics points put every event on one scale, so the whole squad can be read as one line.</p>
            <LevelChart squad={squad} />
          </section>

          <section className="to-card">
            <div className="to-table-head">
              <div>
                <h3 className="to-h2">Club best by event, season by season</h3>
                <p className="to-note" style={{ marginBottom: 0 }}>The fastest {gender === 'F' ? 'woman' : 'man'} of the squad in each event each season. The all-time club best is marked.</p>
              </div>
              <div className="to-filters">
                <select className="select" aria-label="Stroke" value={stroke} onChange={(e) => setStroke(e.target.value)}>
                  {STROKES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </select>
              </div>
            </div>
            <div className="to-table-wrap">
              <table className="to-table to-seasons">
                <thead>
                  <tr><th>Event</th>{shown.map((yy) => <th key={yy} className="to-r">{yy}</th>)}<th className="to-r">Change</th></tr>
                </thead>
                <tbody>
                  {events.map((e) => (
                    <tr key={e.event_id}>
                      <td>{e.name}</td>
                      {shown.map((yy) => {
                        const c = e.seasons[yy]
                        return (
                          <td key={yy} className="to-r">
                            {c ? (
                              <>
                                <span className={`asw-time${e.record_year === yy ? ' to-best' : ''}`}>{c.time}</span>
                                <Link className="to-cell-who" to={`/swimmers/${c.swimmer_id}`}>{c.swimmer}</Link>
                              </>
                            ) : <span className="to-none">—</span>}
                          </td>
                        )
                      })}
                      <td className="to-r asw-num" style={{ fontWeight: 700, color: e.change_cs == null ? 'var(--color-neutral-500)' : e.change_cs <= 0 ? 'var(--asw-fast)' : 'var(--asw-slow)' }}>
                        {e.change_cs == null ? '—' : <>{signed(e.change_cs)}<span className="to-pct">{pct(e.change_pct)} since {e.from_year}</span></>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  )
}
