import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { getSponsors } from '../api/sponsors'
import Pic from './Pic'

// Shown until a real sponsor with a logo is configured in the admin. Only real
// partners belong here: the strip must never show a brand that does not exist.
const DEFAULT_PARTNERS = [
  // Real federation partner: Fédération Royale Marocaine de Natation —
  // official lockup bundled locally (local: true skips the API media prefix)
  { id: 'frmn', name: 'Fédération Royale Marocaine de Natation',
    logo: '/partners/frmn-crest.png', local: true, website: 'https://frmnatation.com' },
]

// Sponsor/partner logo strip, shown site-wide just above the footer
// (mirrors the "GLOBAL PARTNERS" band on worldaquatics.com). Shows the
// bundled real partner until a sponsor with a logo exists in the admin.
// Selective Attention: work screens (admin, import, reports) and sign-in /
// sign-up forms carry no sponsor wall. The 404 page is hidden in CSS
// (audit-chrome.css), because only the router knows that no route matched.
const HIDDEN_ON = /^\/(admin|import|reports|login|register|join)(\/|$)/

export default function Partners() {
  const [partners, setPartners] = useState([])
  const { pathname } = useLocation()

  useEffect(() => {
    let alive = true
    getSponsors({ is_active: true })
      .then((res) => {
        if (!alive) return
        const list = Array.isArray(res.data) ? res.data : res.data?.results || []
        setPartners(list.filter((p) => p.logo))
      })
      .catch(() => { if (alive) setPartners([]) })
    return () => { alive = false }
  }, [])

  const shown = partners.length > 0 ? partners : DEFAULT_PARTNERS

  if (HIDDEN_ON.test(pathname)) return null

  // One quiet band, as federation sites carry their partners: a centred label
  // between two hairlines, then the logos themselves at one height, with no
  // tiles or frames round them (Similarity; the logos are the content).
  return (
    <section className="pt-band" aria-label="Partners">
      <div className="pt-head"><span>Our Partners</span></div>
      <ul className="pt-logos">
        {shown.map((p) => {
          const img = p.local ? (
            // bundled with the site, not an upload
            <img src={p.logo} alt={p.name} title={p.name} loading="lazy" />
          ) : (
            <Pic kind="sponsor" w={256} fill={false} src={p.logo} alt={p.name} title={p.name} />
          )
          return (
            <li key={p.id}>
              {p.website
                ? <a className="pt-logo" href={p.website} target="_blank" rel="noreferrer" aria-label={p.name}>{img}</a>
                : <span className="pt-logo">{img}</span>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
