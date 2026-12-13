import { MapPin, Briefcase, Award, ChevronDown } from 'lucide-react'
import Flag from './Flag'
import Pic from './Pic'
import { nameInitials } from '../utils'

/* One card anatomy for every person directory (coaches, referees).
   Similarity + Prägnanz: identical slots in an identical order on every
   card — photo, name, role, place, then a facts strip and specialty tags —
   so the eye scans the grid instead of re-reading each card. */

export default function PersonCard({
  person, roleLabel, orgLabel, availableLabel = 'Open to offers', expanded, onToggle,
  canEdit, onEdit, children,
}) {
  const p = person
  const inactive = p.is_active === false
  const tags = (p.specializations ? String(p.specializations).split(',') : [])
    .map((s) => s.trim()).filter(Boolean)
  const shown = tags.slice(0, 4)
  return (
    <article className={`ap-person pcard${expanded ? ' open' : ''}${inactive ? ' pcard-inactive' : ''}`}>
      <div
        className="pcard-main row-link"
        role="button"
        tabIndex={0}
        aria-expanded={expanded}
        onClick={onToggle}
        onKeyDown={(e) => {
          if (e.target !== e.currentTarget) return
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onToggle() }
        }}
      >
        <div className="pcard-head">
          <div className="pcard-photo grayscale ap-initials">
            <Pic kind="person" w={240} src={p.photo} fallback={<span aria-hidden="true">{nameInitials(p.name)}</span>} />
          </div>
          <div className="pcard-who">
            <div className="pcard-name">{p.name}</div>
            <div className="pcard-role">{roleLabel || ' '}</div>
            <div className="pcard-where">
              {p.nationality_detail && (
                <>
                  <Flag code={p.nationality_detail.code} name={p.nationality_detail.name} />
                  <span className="pcard-trunc">{p.nationality_detail.name}{p.city ? ` · ${p.city}` : ''}</span>
                </>
              )}
              {!p.nationality_detail && p.city && (
                <span className="pcard-trunc"><MapPin size={12} aria-hidden="true" /> {p.city}</span>
              )}
            </div>
          </div>
          <div className="pcard-tools">
            {canEdit && (
              <button className="btn btn-secondary" style={{ fontSize: 11 }}
                onClick={(e) => { e.stopPropagation(); onEdit() }}>Edit</button>
            )}
            <ChevronDown size={16} aria-hidden="true"
              style={{ transform: expanded ? 'rotate(180deg)' : 'none', transition: 'transform 0.15s', color: 'var(--color-neutral-500)' }} />
          </div>
        </div>

        {/* Fixed fact slots: same order on every card, dimmed when empty */}
        <div className="pcard-facts">
          <div className="pcard-fact">
            <Briefcase size={13} aria-hidden="true" />
            <span className="pcard-trunc" title={orgLabel || undefined}>{orgLabel || '—'}</span>
          </div>
          <div className="pcard-fact">
            <Award size={13} aria-hidden="true" />
            <span className="pcard-trunc">
              {p.years_experience ? <><span className="asw-num">{p.years_experience}</span> yrs experience</> : '—'}
            </span>
          </div>
        </div>

        {(shown.length > 0 || p.is_available || inactive) && (
          <div className="pcard-tags">
            {p.is_available && <span className="pcard-avail">● {availableLabel}</span>}
            {inactive && <span className="tag">Inactive</span>}
            {shown.map((s, i) => <span key={i} className="tag tag-accent">{s}</span>)}
            {tags.length > shown.length && <span className="tag">+{tags.length - shown.length}</span>}
          </div>
        )}
      </div>

      {expanded && children}
    </article>
  )
}
