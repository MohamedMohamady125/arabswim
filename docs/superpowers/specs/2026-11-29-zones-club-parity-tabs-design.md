# Zones: Full Club-Parity Tabs — Design

**Date:** 2026-11-29
**Status:** Approved (design); spec under review
**Author:** Claude + Mohamed
**Extends:** `docs/superpowers/specs/2026-11-28-zones-regional-entity-design.md`

## Goal

Give the Zone profile page (`/zones/:id`) the same tab set a Club (Team)
profile has, so a zone reads as a first-class entity. Every analytical tab is
computed by aggregating across the zone's **member clubs** (the `teams.Team`
rows where `team.zone_id == zone.id`).

## Context

- A **zone** (`zones.Zone`) is an admin-created regional body. Its member
  clubs are `teams.Team` rows pointed at it by the `Team.zone` FK.
- A **club** is a `teams.Team`. All of a club's analytical tabs are powered by
  `TeamViewSet` actions that scope to the club by its **name string**:
  `Result.team __iexact`, `Swimmer.club __iexact`, `Medal.result__team`, and a
  `Record` name-match. The reusable helpers are `_roster_ids`,
  `_full_report_results`, `_full_report_medals`, `_other_arab_club_names`
  (all in `backend/teams/views.py`).
- The zone profile today has six tabs: Overview, Clubs, Swimmers, Meets,
  Medals, Board — all served by the existing `/api/v1/zones/{id}/profile/` and
  `/medals/` actions, which already compute over the member-club name set
  (`backend/zones/views.py` `_club_names_lc`, `_roster`, `_medal_qs`).

### Why this generalizes cleanly

Because a club is identified by a **name**, not a FK, "the data for one club"
is "the data for one name." "The data for a zone" is therefore "the data for
the **set** of its member-club names." Each single-name `__iexact` filter
becomes a case-insensitive `__in` over
`Team.objects.filter(zone=zone).values_list('name', flat=True)`. The
"exclude swims done for other Arab clubs" guard (which prevents double-counting
a swimmer who moved clubs) becomes "exclude swims done for Arab clubs that are
**not** members of this zone."

## Tab Inventory

Data-driven hide stays the rule (Prägnanz): a tab appears only when it has
data. Final zone tab set, grouped as in `TeamDetail.jsx`:

- **Core:** Overview · Clubs · Swimmers · Meets · Records · Medals · Rankings
- **Analytics:** Statistics · Progression · Squad Depth · Compare · Prediction
- **Content:** News · Multimedia · Board · Training

A club's "Team" tab (coaches + swimmers) is covered on the zone by the existing
**Clubs** and **Swimmers** tabs. **Meets** is zone-specific (already present).

### Out of scope

- **Qualifying** (federation tab): a national-standard concept keyed to the
  parent country. A zone sits inside one country, so a Qualifying tab would
  duplicate that country's page verbatim. Excluded by decision.
- **Coaches/Referees** as a separate zone tab: clubs surface coaches inside
  the Team tab; zones surface personnel via Board. No new coaches endpoint.
- No new **authoring** surface for zone News/Media/Training: the zone
  aggregates its member clubs' existing content (read-only roll-up).

## Architecture

### Backend: `zones/aggregates.py` (new)

Pure functions that take a `Zone` (or its resolved member-club name set +
country) and return the same querysets/shapes the team helpers return, scoped
to the member-club name set. This mirrors the `TeamViewSet` helpers without
modifying them (clubs are the most-used pages; leave their code untouched).

Functions (names fixed here so the plan and tests agree):

- `member_club_names(zone) -> list[str]` — member clubs' names.
- `roster_ids(zone) -> list[int]` — swimmer ids who raced for a member club
  (`Result.team` case-insensitive `__in` member names, `is_relay_team=False`).
- `non_member_arab_club_names(zone) -> list[str]` — non-national Arab/GCC
  `Team.name` values **excluding** this zone's member clubs; used as the
  exclude-set so a swimmer's swims for clubs outside the zone don't count.
- `full_report_results(zone) -> QuerySet[Result]` — results of roster swimmers,
  minus swims whose `team` is in `non_member_arab_club_names`.
- `full_report_medals(zone) -> QuerySet[Medal]` — medals of roster swimmers,
  minus medals whose `result.team` is in `non_member_arab_club_names`.

The zone helpers reproduce the team helpers' semantics; any divergence is a
bug. Tests assert a single-club zone's aggregate equals that club's own
endpoint output.

### Backend: new `ZoneViewSet` actions

Mirror the team action **paths and payload shapes** so the frontend can reuse
the shared components with only a base-path swap. Each is `GET`, read-only,
`pagination_class = None` to match the team actions:

| Zone action | Path | Mirrors team | Scoped via |
|---|---|---|---|
| `records` | `/zones/{id}/records/` | `records` | `Record` name-match over member names |
| `stats` | `/zones/{id}/stats/` | `stats` | `full_report_*` + member-name swimmer set |
| `ranking` | `/zones/{id}/ranking/` | `ranking` | zone-vs-zone in same country (see below) |
| `progression` | `/zones/{id}/progression/` | `progression` | `full_report_results` |
| `season_progression` | `/zones/{id}/season-progression/` | `season_progression` | `full_report_results` |
| `depth` | `/zones/{id}/depth/` | `depth` | `full_report_results` |
| `prediction` | `/zones/{id}/prediction/` | `prediction` | `full_report_results` |
| `times` | `/zones/{id}/times/` | `times` | `full_report_results` |

`profile` and `medals` already exist and stay as-is.

**Rankings (zone-vs-zone).** The club `ranking` ranks clubs within a country by
medal count. The zone version ranks **zones within the same country**: for each
zone in `zone.country`, count medals via `full_report_medals(z)`, return rows
shaped `{ zone_id, zone_name, logo, gold, silver, bronze, total }` sorted by
total. The own zone is highlighted client-side (same as clubs). Peer set =
`Zone.objects.filter(country=zone.country)`.

**Prediction** reuses `predictions.views` helpers exactly as the team action
does, matching the member-club names against the computed meet-outlook `club`
field (case-insensitive `__in` member names).

### Backend: FK-scoped content (`?zone=` filter)

News, Multimedia, and Training are team-FK rows filtered by query param. Add a
`?zone=<id>` filter to each ViewSet that resolves to `team__zone_id=<id>`
(aggregating all member clubs' rows), alongside the existing `?team=`:

- `news.views.ArticleViewSet` — add `zone` param → `qs.filter(team__zone_id=...)`.
- `media_app.views.AlbumViewSet` — add `zone` param → `qs.filter(team__zone_id=...)`.
- `teams.views.TrainingSessionViewSet` — add `zone` param → `qs.filter(team__zone_id=...)`.

Guard each with `str(zone).isdigit()` → else `qs.none()` (Postel's Law, matching
the existing zone country filter).

### Frontend

1. **Zone API** (`modernist/src/api/zones.js`): add `getZoneRecords`,
   `getZoneStats`, `getZoneRanking`, `getZoneProgression`, `getZoneDepth`,
   `getZonePrediction`, `getZoneTimes`, mirroring the team helpers.

2. **Parameterize the four self-fetching shared components** so they can fetch
   from `/zones/{id}/…` instead of `/teams/{id}/…`, defaulting to teams so club
   pages are unchanged:
   - `ProgressionTab`, `PredictionTab` (`components/team/TeamOutlook.jsx`),
     `DepthTab` (`components/team/TeamWidgets.jsx`): add a `basePath = '/teams'`
     prop; build the request URL from it. `TeamDetail` passes nothing (keeps
     `/teams`); `ZoneProfile` passes `basePath="/zones"`.
   - `TrainingCalendar` (`components/TrainingCalendar.jsx`): already supports
     `teamId`/`academyId`; add a `zoneId` prop that sends `?zone=`.

3. **Extract two inline tab bodies** from `TeamDetail.jsx` into shared
   components, imported by both pages (DRY; club behavior must stay identical):
   - `components/team/StatisticsTab.jsx` (from `TeamDetail.jsx:513`).
   - `components/team/CompareTab.jsx` (from `TeamDetail.jsx:839`) — its
     "entities to compare" source becomes a prop (`fetchPeers`), so the club
     page passes `getTeams({country})` and the zone page passes
     `getZones({country})`, each composing the other entity's
     profile/stats/records.

4. **ZoneProfile.jsx** gains the new tabs, building the `photoById` / `sexById`
   maps from `profile.roster` and `medalBoxes` from
   `profile.classification_breakdown` (same derivation as `TeamDetail`), and
   renders Ranking/News/Multimedia with small local blocks mirroring the club
   ones (these are short; extraction optional, replication acceptable).
   `kind="zone"` is passed where components use it for labels.

## Data Flow

`ZoneProfile` mounts → loads `profile` + `medals` (as today) + the new
aggregate endpoints on demand per active tab (Progression/Depth/Prediction self-
fetch; Records/Stats/Ranking/Times load with the profile bundle, matching
`TeamDetail`'s `Promise.allSettled`). Each aggregate endpoint resolves the
member-club name set once and runs the shared `zones/aggregates.py` queries.

## Error Handling & Edge Cases (Review Focus)

1. **Zero-member zone** → every aggregate returns empty; all analytics tabs
   hide. Must not 500.
2. **Swimmer who moved between a member and a non-member club** → their swims
   for the non-member club are excluded (the `non_member_arab_club_names`
   guard). Prevents inflating zone totals.
3. **Two member clubs, same swimmer swam for both** → counted once (roster is a
   distinct swimmer-id set); medals/records de-duplicated as the team helpers do.
4. **Case/whitespace in club names** → all matches case-insensitive, matching
   the existing zone profile behavior.
5. **Non-numeric `?zone=`** on News/Media/Training → `qs.none()`, no 500.
6. **Club pages unchanged** → extracting StatisticsTab/CompareTab and adding the
   `basePath` default must leave `TeamDetail` behavior identical; the existing
   team test suite is the guard.

## Testing

- Per zone endpoint, RED→GREEN: build a country with two clubs assigned to one
  zone, seed results/medals/records, assert the zone endpoint's aggregate equals
  the union of the two clubs' own endpoint outputs.
- Single-club zone: assert the zone endpoint equals that one club's team
  endpoint (parity check).
- Zero-member zone: assert empty payloads, HTTP 200.
- Exclusion: a roster swimmer with a swim for a non-member Arab club — assert
  that swim is excluded from the zone's results/medals.
- `?zone=` filters on News/Media/Training: assert member clubs' rows returned,
  non-member excluded, non-numeric safe.
- Regression: full `backend/teams` + `backend/importer` + `backend/zones`
  suites green after the frontend extractions and backend additions.
- Frontend: `vite build` clean; visual check of each new zone tab in prod after
  deploy (behind the prelaunch gate, admins can preview).

## Global Constraints

- Brand color tokens only (`theme.css`), never invented hex.
- Writes need JWT; these are all read-only `IsAdminOrReadOnly` GET actions
  (public reads once the `zones` flag is on).
- Local dev/tests require `DEBUG=True`.
- No Claude attribution in commits/PRs.
- Deploy after completion: push `modernist` (Railway + Vercel auto), Firebase
  hosting manual.
- Manual admin edits always win; these endpoints only read.

## File Map

**Backend (new):** `zones/aggregates.py`, test additions in `zones/tests.py`.
**Backend (modified):** `zones/views.py` (8 actions), `zones/serializers.py` (if
ranking needs a row serializer), `news/views.py`, `media_app/views.py`,
`teams/views.py` (TrainingSession `?zone=` only — no club-logic change).
**Frontend (new):** `components/team/StatisticsTab.jsx`,
`components/team/CompareTab.jsx`.
**Frontend (modified):** `api/zones.js`, `pages/ZoneProfile.jsx`,
`pages/TeamDetail.jsx` (import the extracted components),
`components/team/TeamOutlook.jsx`, `components/team/TeamWidgets.jsx`,
`components/TrainingCalendar.jsx`.
