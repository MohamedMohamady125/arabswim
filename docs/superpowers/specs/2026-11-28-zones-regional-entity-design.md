# Swimming Zones (Regional entity) — Design

**Date:** 2026-11-28
**Status:** Approved (conversational design)
**Author:** Mohamed + Claude

## 1. Intent

Egyptian (and other Arab) federations organise swimming into **regional
zones** — e.g. *Cairo Swimming Zone*, *Alexandria Swimming Zone*. Each zone
has its own board, member clubs, swimmers and meets. The platform currently
models clubs/academies (as `Team` rows) and federations (as `CountryProfile`)
but has no zone concept.

This feature adds:

1. A new **Zone** entity, a first-class sibling of clubs/federations, with
   all the tabs a club page has.
2. A **Regional** meet classification whose import flow cascades
   **Regional → Country → Zone**, tagging the meet to a zone.
3. **Pre-seeded** zone lists for Egypt, Tunisia, Algeria and Morocco at the
   top administrative-division level.

Success = admin can open a Zone page showing its board, member clubs,
swimmers and meets; admin can import a meet classified Regional and attach it
to a zone; the four countries ship with their divisions already listed.

## 2. Decisions (confirmed with user)

| Decision | Choice | Why |
|----------|--------|-----|
| Zone storage | **Dedicated `Zone` model** (not a `Team` flag) | Keeps zones out of team rankings / medal standings / team stats / importer name-matching. No fragile exclusion points. |
| Zone content | **Member clubs + classified meets** | Clubs tagged to a zone (nullable `Team.zone` FK); swimmers roll up from member clubs; meets = championships classified to the zone. |
| Seed granularity | **Top admin division** | Egypt 27 governorates, Tunisia 24 governorates, Algeria 58 wilayas, Morocco 12 regions. Admin edits/merges later. |
| Country step in importer | **Reuse existing Country dropdown** (no duplicate "Country" sub-classification rows) | Same 3-step UX (Regional → Country → Zone), no redundant data. |

## 3. Backend data model

New Django app: **`zones`**.

### 3.1 `Zone`
Mirrors the club profile fields so the frontend reuses every club tab.

```
name                 CharField(200)           # unique per country, not globally
country              FK(core.Country)         # required (PROTECT)
logo                 ImageField  (zones/logos/)
banner               ImageField  (zones/banners/)
founded_year         IntegerField  null
description          TextField  blank
website              URLField  blank
address              TextField  blank
email                EmailField  blank
phone                CharField(30) blank
instagram_url        CharField(200) blank
facebook_url         CharField(200) blank
youtube_url          CharField(200) blank
tiktok_url           CharField(200) blank
x_url                CharField(200) blank
country_manually_set BooleanField  default False   # reserved; imports never touch zones
created_at / updated_at
```

- `unique_together = (country, name)` — "Cairo" can't repeat within Egypt, but
  two countries may both have a similarly named division.
- `ordering = ['country', 'name']`.

### 3.2 `ZoneBoardMember`
Same shape as `teams.BoardMember`, FK `zone`. Fields: `name`, `role`, `photo`
(`zones/board/`), `email`, `phone`, `bio`, `order`.

### 3.3 `ZoneTrophy`
Same shape as `teams.Trophy`, FK `zone`. Fields: `name`, `year`.

### 3.4 `Team.zone`
```
zone  FK(zones.Zone, on_delete=SET_NULL, null=True, blank=True, related_name='clubs')
```
How a club is tagged into a zone. Import never sets it; admin sets it by hand.
No training-calendar model for zones (a zone is not a training venue).

### 3.5 `Championship.zone`
```
zone  FK(zones.Zone, on_delete=SET_NULL, null=True, blank=True, related_name='championships')
```
Set when a meet is classified Regional and a zone is chosen in the importer.
A zone's Meets tab = championships where `zone = this`.

## 4. Seed data (data migration)

One `Zone` row per division, `country_manually_set=False`. Seeds only for
countries already present in `core.Country`; skips silently if a country row
is absent (idempotent — safe to re-run, keyed on `(country, name)`).

- **Egypt — 27 governorates**
- **Tunisia — 24 governorates**
- **Algeria — 58 wilayas**
- **Morocco — 12 regions**

Full lists in Appendix A.

The migration also seeds the **"Regional"** `Classification` row (idempotent
`get_or_create`) under an appropriate `ClassificationCategory` if the existing
seed pattern uses one.

## 5. API

`zones` app, `IsAuthenticatedOrReadOnly` + SessionAuthentication (matches the
project security model: reads public, writes need JWT). Image uploads go
through `core/uploads.validate_image`.

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/zones/` | GET | List zones; `?country=<id>` filter (used by the importer cascade). Paginated like teams. |
| `/zones/` | POST | Create zone (admin). |
| `/zones/:id/` | GET | Zone profile payload. |
| `/zones/:id/` | PATCH/DELETE | Edit/remove (admin). |
| `/zones/:id/board/` + nested | CRUD | Board members (mirror teams). |
| `/zones/:id/trophies/` + nested | CRUD | Trophies (mirror teams). |

**`ZoneSerializer`** mirrors `TeamSerializer`. The profile (`GET /zones/:id/`)
payload assembles:
- zone fields + board + trophies,
- **member clubs** = `Team.objects.filter(zone=zone)`,
- **swimmers** rolled up from member clubs (reuse the team→swimmers helper,
  unioned across member clubs; de-duplicated),
- **meets** = `Championship.objects.filter(zone=zone, is_published=True)`.

Zones are **excluded** from all team/club aggregates by construction (separate
table) — no changes needed to rankings/medals/team-stats code.

## 6. Frontend

- **`Zones.jsx`** — list page, mirrors `Academies.jsx` (grid of zone cards,
  grouped/filterable by country). Laws of UX: Proximity + Common Region
  (country groups), Prägnanz (simple cards), Jakob's Law (same card pattern
  as Academies/Teams).
- **`ZoneProfile.jsx`** — mirrors `TeamDetail.jsx`, reusing the shared club
  widgets (`components/team/TeamWidgets.jsx`) for Overview, Swimmers, Meets,
  Records, Board, Trophies, Stats. No bespoke widgets unless a tab has no data
  source (then it's hidden, not empty).
- **Routes** `/zones` and `/zones/:id` in `App.jsx`, wrapped in
  `RequireFeature flag="zones"`.
- **Nav** entry in `Layout.jsx` next to Academies/Teams.
- **`api/zones.js`** — `getZones({country})`, `getZone(id)`, plus board/trophy
  writers mirroring the teams client.

## 7. Launch toggle

Add a **`zones`** row to the `SiteFeature` model/seed (see
`project_launch_toggles`), default hidden pre-launch like HOF/coaches/news.
Admin dashboard gets a toggle for it.

## 8. Importer zone cascade

- `Import.jsx`: `champForm` gains a `zone` field. When the chosen
  `classification` is **Regional**, render a **Zone** `<select>` populated by
  `getZones({ country: champForm.country })`; it reacts to country changes and
  clears if the country changes. Disabled with a hint until a country is
  picked. Not shown / cleared for non-Regional classifications.
- The zone dropdown prefills from the Excel `Zone` column if one exists
  (match by name within the country), mirroring the existing
  sub-classification prefill — optional, best-effort.
- Confirm/create path (`importer/views.py` + `championships` create/update)
  accepts and stores `Championship.zone`. Manual admin edit of a meet's zone
  always wins (per `feedback_manual_overrides_win`).

## 9. Testing

- Backend: `zones` API tests (list/filter/detail/create, board + trophy CRUD,
  permission checks) mirroring teams tests; a test that a meet created with a
  zone exposes it on `GET /zones/:id/` meets; seed-migration test that the four
  countries get their expected row counts. Run with `DEBUG=True`.
- Frontend: build passes; manual visual check of `/zones` and a zone profile
  (desktop + phone per `feedback_verify_visually`).

## 10. Deploy

Per `feedback_always_deploy`: push to `modernist` (Railway auto-migrate +
runs the seed migration via `start.sh`), confirm Railway SUCCESS, deploy
Firebase, let Vercel auto-deploy.

## 11. Out of scope (YAGNI)

- Zone-level training calendar.
- Zone owner self-service accounts / invite links (can mirror
  `project_invite_links` later if asked).
- Auto-assigning clubs to zones from meet data (admin tags by hand).
- Zone-vs-zone comparison / zone rankings pages.

---

## Appendix A — Seed lists

**Egypt (27 governorates):** Cairo, Giza, Alexandria, Dakahlia, Red Sea,
Beheira, Fayoum, Gharbia, Ismailia, Menofia, Minya, Qalyubia, New Valley,
Suez, Aswan, Assiut, Beni Suef, Port Said, Damietta, Sharqia, South Sinai,
Kafr El Sheikh, Matrouh, Luxor, Qena, North Sinai, Sohag.

**Tunisia (24 governorates):** Ariana, Béja, Ben Arous, Bizerte, Gabès, Gafsa,
Jendouba, Kairouan, Kasserine, Kebili, Kef, Mahdia, Manouba, Medenine,
Monastir, Nabeul, Sfax, Sidi Bouzid, Siliana, Sousse, Tataouine, Tozeur,
Tunis, Zaghouan.

**Algeria (58 wilayas):** Adrar, Chlef, Laghouat, Oum El Bouaghi, Batna,
Béjaïa, Biskra, Béchar, Blida, Bouira, Tamanrasset, Tébessa, Tlemcen, Tiaret,
Tizi Ouzou, Algiers, Djelfa, Jijel, Sétif, Saïda, Skikda, Sidi Bel Abbès,
Annaba, Guelma, Constantine, Médéa, Mostaganem, M'Sila, Mascara, Ouargla,
Oran, El Bayadh, Illizi, Bordj Bou Arréridj, Boumerdès, El Tarf, Tindouf,
Tissemsilt, El Oued, Khenchela, Souk Ahras, Tipaza, Mila, Aïn Defla, Naâma,
Aïn Témouchent, Ghardaïa, Relizane, Timimoun, Bordj Badji Mokhtar,
Ouled Djellal, Béni Abbès, In Salah, In Guezzam, Touggourt, Djanet,
El M'Ghair, El Meniaa.

**Morocco (12 regions):** Tanger-Tétouan-Al Hoceïma, Oriental, Fès-Meknès,
Rabat-Salé-Kénitra, Béni Mellal-Khénifra, Casablanca-Settat, Marrakesh-Safi,
Drâa-Tafilalet, Souss-Massa, Guelmim-Oued Noun, Laâyoune-Sakia El Hamra,
Dakhla-Oued Ed-Dahab.
