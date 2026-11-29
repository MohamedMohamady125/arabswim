# Zones Full Club-Parity Tabs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the Zone profile every analytical and content tab a Club has, computed by aggregating across the zone's member clubs.

**Architecture:** A zone's data = a club's data with one club name replaced by the set of member-club names. A new `zones/aggregates.py` holds the name-set querysets; new read-only `/zones/{id}/…` actions mirror the team actions' paths and payload shapes, so the frontend reuses the shared club tab components with only a base-path swap. News/Media/Training gain a `?zone=` roll-up filter. Club code (`TeamViewSet`) is left untouched; two inline club tab bodies are extracted so both pages share them.

**Tech Stack:** Django + DRF (backend), React/Vite (modernist frontend).

**Spec:** `docs/superpowers/specs/2026-11-29-zones-club-parity-tabs-design.md`

## Global Constraints

- Brand color tokens only (`theme.css`); never invent hex.
- All new endpoints are read-only `IsAdminOrReadOnly` GET actions, `pagination_class = None`.
- Local dev/tests require `DEBUG=True SECRET_KEY=test`.
- No Claude attribution in commits/PRs.
- Deploy after completion: push `modernist` (Railway + Vercel auto), Firebase hosting manual (`cd modernist && npx vite build && firebase deploy --only hosting --project aqua-athletic-41fad`).
- These endpoints only read; manual admin edits are never touched.
- All club-name matching is case-insensitive, matching the existing zone profile.
- GateGuard hook is active: state facts before first-touch Edit/Write and before new files; use Bash heredocs for new source files if it blocks.

## Review Focus

- **Zero-member zone** → every aggregate endpoint returns empty and HTTP 200, never 500 (Task 1 + Task 2 tests).
- **Swimmer moved from a member club to a non-member Arab club** → their non-member swims are excluded from the zone's results/medals (Task 1 test).
- **Same swimmer on two member clubs** → counted once in roster/medals (Task 2 test).
- **Non-numeric `?zone=`** on News/Media/Training → `qs.none()`, no 500 (Task 6 test).
- **Club pages unchanged** after extracting StatisticsTab/CompareTab and adding the `basePath` default (Task 8–10: pure moves; team suite + vite build are the guard).

---

### Task 1: Zone aggregate helpers

**Files:**
- Create: `backend/zones/aggregates.py`
- Test: `backend/zones/tests.py` (new class `ZoneAggregateTests`)

**Interfaces:**
- Consumes: `zones.models.Zone`; `teams.models.Team` (`zone` FK, `name`, `is_national_team`, `country.region`); `championships.models.Result` (`team`, `swimmer`, `swimmer.is_relay_team`); `medals.models.Medal` (`swimmer`, `result.team`).
- Produces (all take a `Zone`):
  - `member_club_names(zone) -> list[str]`
  - `roster_ids(zone) -> list[int]`
  - `non_member_arab_club_names(zone) -> list[str]`
  - `full_report_results(zone) -> QuerySet[Result]`
  - `full_report_medals(zone) -> QuerySet[Medal]`

- [ ] **Step 1: Write the failing tests** in `ZoneAggregateTests`:
  - `test_single_club_zone_roster_matches_club` — a zone with one member club; assert `set(roster_ids(zone))` equals the swimmer ids who have a `Result` with `team__iexact` that club's name (`is_relay_team=False`).
  - `test_two_club_zone_roster_is_union` — two member clubs; assert `roster_ids` is the union of both clubs' racers, each swimmer id once.
  - `test_non_member_swim_excluded` — a roster swimmer also has a `Result` for a non-member Arab club; assert that result is absent from `full_report_results(zone)` and its medal absent from `full_report_medals(zone)`.
  - `test_zero_member_zone_is_empty` — a zone with no clubs; assert `roster_ids == []`, `full_report_results(zone)` and `full_report_medals(zone)` are empty, no exception.
- [ ] **Step 2: Run** `manage.py test zones.tests.ZoneAggregateTests` → Expected: FAIL (module `zones.aggregates` not found).
- [ ] **Step 3: Implement** the five functions in `backend/zones/aggregates.py`. Mirror the semantics of `TeamViewSet._roster_ids`, `_other_arab_club_names`, `_full_report_results`, `_full_report_medals` (`backend/teams/views.py`), but: member names from `Team.objects.filter(zone=zone).values_list('name', flat=True)`; the exclude-set = non-national Arab/GCC `Team.name` **excluding** member names; all name comparisons case-insensitive (`Lower(...)` / `__iexact` / `__in` over lowercased names).
- [ ] **Step 4: Run** the same test → Expected: PASS (4/4).
- [ ] **Step 5: Commit** `git add backend/zones/aggregates.py backend/zones/tests.py && git commit -m "zones: member-club aggregate helpers"`.

---

### Task 2: Zone records / stats / times actions

**Files:**
- Modify: `backend/zones/views.py` (`ZoneViewSet`)
- Test: `backend/zones/tests.py` (new class `ZoneReportEndpointTests`)

**Interfaces:**
- Consumes: Task 1 helpers; existing `TeamViewSet.records/stats/times` as the parity oracle.
- Produces: GET actions `records` (`/zones/{id}/records/`), `stats` (`/zones/{id}/stats/`), `times` (`/zones/{id}/times/`), each payload-shaped identically to the matching team action.

- [ ] **Step 1: Write the failing tests:**
  - `test_records_single_club_zone_matches_team` — one club in a zone; assert `GET /api/v1/zones/{zid}/records/` JSON equals `GET /api/v1/teams/{cid}/records/` JSON.
  - `test_stats_single_club_zone_matches_team` — same for `/stats/`.
  - `test_times_single_club_zone_matches_team` — same for `/times/`.
  - `test_two_club_zone_records_is_union` — two clubs; assert the zone `/records/` row set equals the union of both clubs' `/records/` rows (dedup by record identity).
  - `test_same_swimmer_two_clubs_counted_once` — a swimmer on both member clubs; assert the swimmer appears once in `/stats/` swimmer count.
  - `test_zero_member_zone_records_empty_200` — zone with no clubs; assert `/records/` is HTTP 200 with an empty list.
- [ ] **Step 2: Run** `manage.py test zones.tests.ZoneReportEndpointTests` → Expected: FAIL (actions 404 / not found).
- [ ] **Step 3: Implement** `records`, `stats`, `times` as `@action(detail=True, methods=['get'])` on `ZoneViewSet`, each reproducing the body of the matching `TeamViewSet` action but sourcing roster/results/medals from `zones.aggregates` and the records name-match from `member_club_names`. Respect the same query params the team actions read (`times`: `event`, `gender`, `year`).
- [ ] **Step 4: Run** the tests → Expected: PASS (6/6).
- [ ] **Step 5: Commit.**

---

### Task 3: Zone progression / season-progression / depth actions

**Files:**
- Modify: `backend/zones/views.py`
- Test: `backend/zones/tests.py` (new class `ZoneOutlookEndpointTests`)

**Interfaces:**
- Consumes: Task 1 helpers; `TeamViewSet.progression/season_progression/depth` as oracle.
- Produces: GET actions `progression` (`/zones/{id}/progression/`), `season_progression` (`url_path='season-progression'`), `depth` (`/zones/{id}/depth/`), same param names and payload shapes as the team actions.

- [ ] **Step 1: Write the failing tests** — for a one-club zone, assert each endpoint's JSON equals the matching team endpoint's JSON for the same params: `progression` with `?stroke=Freestyle&pool=LCM`; `season_progression` with `?pool=LCM&gender=M`; `depth` with `?pool=LCM`. Plus `test_depth_two_club_zone_runs_200` asserting a two-club zone `/depth/` returns 200.
- [ ] **Step 2: Run** `manage.py test zones.tests.ZoneOutlookEndpointTests` → Expected: FAIL.
- [ ] **Step 3: Implement** the three actions mirroring the team bodies over `zones.aggregates.full_report_results`. Use DRF `url_path='season-progression'` for `season_progression`.
- [ ] **Step 4: Run** → Expected: PASS.
- [ ] **Step 5: Commit.**

---

### Task 4: Zone prediction action

**Files:**
- Modify: `backend/zones/views.py`
- Test: `backend/zones/tests.py` (new class `ZonePredictionEndpointTests`)

**Interfaces:**
- Consumes: Task 1 helpers; `TeamViewSet.prediction` and `predictions.views` helpers as oracle.
- Produces: GET action `prediction` (`/zones/{id}/prediction/`), param `pool` (default `LCM`), same payload shape as the team action.

- [ ] **Step 1: Write the failing test** `test_prediction_single_club_zone_matches_team` — one-club zone; assert `GET /zones/{zid}/prediction/?pool=LCM` equals `GET /teams/{cid}/prediction/?pool=LCM`. Plus `test_prediction_zero_member_zone_200` asserting empty-zone 200.
- [ ] **Step 2: Run** → Expected: FAIL.
- [ ] **Step 3: Implement** `prediction` mirroring the team body over `full_report_results`; match the member-club names (case-insensitive) against the meet-outlook `club` field where the team action matches `team.name`.
- [ ] **Step 4: Run** → Expected: PASS.
- [ ] **Step 5: Commit.**

---

### Task 5: Zone ranking action (zone-vs-zone)

**Files:**
- Modify: `backend/zones/views.py`
- Test: `backend/zones/tests.py` (new class `ZoneRankingEndpointTests`)

**Interfaces:**
- Consumes: Task 1 `full_report_medals`.
- Produces: GET action `ranking` (`/zones/{id}/ranking/`) returning a list of rows `{ zone_id: int, zone_name: str, logo: str|None, gold: int, silver: int, bronze: int, total: int }`, one per zone in the same country, sorted by `total` desc then `zone_name`.

- [ ] **Step 1: Write the failing tests:**
  - `test_ranking_lists_country_zones_by_total` — two zones in one country with differing medal counts; assert both appear as rows with correct gold/silver/bronze/total, ordered by total desc.
  - `test_ranking_excludes_other_country_zones` — a zone in a different country is absent.
- [ ] **Step 2: Run** `manage.py test zones.tests.ZoneRankingEndpointTests` → Expected: FAIL.
- [ ] **Step 3: Implement** `ranking`: for each `Zone.objects.filter(country=zone.country)`, tally `full_report_medals(z)` by `medal_type` into the row dict; return the sorted list.
- [ ] **Step 4: Run** → Expected: PASS.
- [ ] **Step 5: Commit.**

---

### Task 6: `?zone=` roll-up filter on News / Media / Training

**Files:**
- Modify: `backend/news/views.py` (`ArticleViewSet.get_queryset`)
- Modify: `backend/media_app/views.py` (`AlbumViewSet.get_queryset`)
- Modify: `backend/teams/views.py` (`TrainingSessionViewSet.get_queryset`)
- Test: `backend/zones/tests.py` (new class `ZoneContentFilterTests`)

**Interfaces:**
- Consumes: `Team.zone` FK.
- Produces: each ViewSet accepts `?zone=<id>` → `qs.filter(team__zone_id=<id>)`; non-numeric → `qs.none()`.

- [ ] **Step 1: Write the failing tests** — assign two clubs to a zone; create an Article, an Album, and a TrainingSession on member clubs and one on a non-member club; assert `GET /api/v1/news/?zone={zid}`, `/media/albums/?zone={zid}`, `/training-sessions/?zone={zid}` each return only the member-club rows; assert `?zone=abc` returns an empty list (HTTP 200).
- [ ] **Step 2: Run** `manage.py test zones.tests.ZoneContentFilterTests` → Expected: FAIL.
- [ ] **Step 3: Implement** the `zone` param in each `get_queryset` (guard `str(zone).isdigit()` else `qs.none()`), leaving the existing `team`/`country`/`academy`/`month` filters intact.
- [ ] **Step 4: Run** → Expected: PASS. Then run `manage.py test news media_app teams.tests` to confirm no regression in those apps.
- [ ] **Step 5: Commit.**

---

### Task 7: Zone API client helpers

**Files:**
- Modify: `modernist/src/api/zones.js`

**Interfaces:**
- Produces: `getZoneRecords(id)`, `getZoneStats(id)`, `getZoneRanking(id)`, `getZoneTimes(id, params)`, `getZoneProgression(id, params)`, `getZoneDepth(id, params)`, `getZonePrediction(id, params)` — each `GET /zones/{id}/<action>/` with the matching path from Tasks 2–5.

- [ ] **Step 1: Add** the seven helpers mirroring the team equivalents (use the `season-progression` path for the season-progression variant if used).
- [ ] **Step 2: Verify** `cd modernist && npx vite build` → Expected: exit 0 (no unresolved imports). Commit.

---

### Task 8: `basePath` prop on self-fetching shared tabs

**Files:**
- Modify: `modernist/src/components/team/TeamOutlook.jsx` (`ProgressionTab`, `PredictionTab`)
- Modify: `modernist/src/components/team/TeamWidgets.jsx` (`DepthTab`)
- Modify: `modernist/src/components/TrainingCalendar.jsx`

**Interfaces:**
- Produces: `ProgressionTab`/`PredictionTab`/`DepthTab` accept `basePath = '/teams'` and build their request URL from it (`${basePath}/${id}/...`); `TrainingCalendar` accepts a `zoneId` prop that sends `?zone=` (mirroring its existing `academyId`→`?academy=`). All default to current behavior.

- [ ] **Step 1: Add** the `basePath` prop (default `'/teams'`) to the three tab components; replace the hardcoded `/teams/${id}/...` with `${basePath}/${id}/...`. Add `zoneId` to `TrainingCalendar`.
- [ ] **Step 2: Verify** `TeamDetail.jsx` still renders these with no `basePath` (club pages keep `/teams`): grep that the call sites are unchanged. Run `npx vite build` → Expected: exit 0.
- [ ] **Step 3: Commit.**

---

### Task 9: Extract `StatisticsTab` to a shared component

**Files:**
- Create: `modernist/src/components/team/StatisticsTab.jsx`
- Modify: `modernist/src/pages/TeamDetail.jsx` (remove the inline `StatisticsTab` definition at ~line 513; import from the new file)

**Interfaces:**
- Produces: `StatisticsTab({ team, times, medals, records, stats, ranking, medalBoxes, photoById, sexById })` — identical prop contract to the current inline component.

- [ ] **Step 1: Move** the inline `StatisticsTab` definition verbatim into the new file (pure cut-paste; carry its imports). Export it; import it in `TeamDetail.jsx`.
- [ ] **Step 2: Verify** `npx vite build` → Expected: exit 0. The club Statistics tab must render unchanged (same props passed from `TeamDetail`).
- [ ] **Step 3: Commit.**

---

### Task 10: Extract `CompareTab` to a shared component with a peers source

**Files:**
- Create: `modernist/src/components/team/CompareTab.jsx`
- Modify: `modernist/src/pages/TeamDetail.jsx` (remove inline `CompareTab` at ~line 839; import it; pass `fetchPeers`/`fetchOther`)

**Interfaces:**
- Consumes: Task 7 zone helpers (for the zone page's use in Task 11).
- Produces: `CompareTab({ team, profile, stats, records, ranking, fetchPeers, fetchOther, kind })` where `fetchPeers(countryId) -> Promise<entityList>` supplies the picker options and `fetchOther(otherId) -> Promise<[profile, stats, records]>` loads the compared entity. `TeamDetail` passes `fetchPeers={(c) => getTeams({ country: c, page_size: 300 })}` and a `fetchOther` that composes the team profile/stats/records loaders, preserving current behavior.

- [ ] **Step 1: Move** `CompareTab` into the new file; replace its hardcoded `getTeams(...)` and team-endpoint fetches with the `fetchPeers`/`fetchOther` props. Wire `TeamDetail` to pass the team versions.
- [ ] **Step 2: Verify** `npx vite build` → Expected: exit 0. Club Compare tab behaves as before (picker lists country clubs; comparison loads).
- [ ] **Step 3: Commit.**

---

### Task 11: Wire all new tabs into `ZoneProfile`

**Files:**
- Modify: `modernist/src/pages/ZoneProfile.jsx`

**Interfaces:**
- Consumes: Task 7 zone API helpers; Task 8 components with `basePath="/zones"` / `zoneId`; Task 9 `StatisticsTab`; Task 10 `CompareTab` with `fetchPeers={(c) => getZones({ country: c })}` and a zone `fetchOther`; the `?zone=` content filters from Task 6 via `getArticles({ zone: id })` / `getAlbums({ zone: id })`.

- [ ] **Step 1: Add** the new tabs to the `tabs` memo (data-driven hide): Records, Rankings, Statistics, Progression, Squad Depth, Compare, Prediction, News, Multimedia, Training — grouped Core / Analytics / Content. Load Records/Stats/Ranking/Times with the profile bundle (`Promise.allSettled`); let Progression/Depth/Prediction/Training self-fetch via `basePath="/zones"` / `zoneId`. Build `photoById`/`sexById` from `profile.roster` and `medalBoxes` from `profile.classification_breakdown` (same derivation as `TeamDetail`). Pass `kind="zone"`.
- [ ] **Step 2: Add** News and Multimedia blocks (local, mirroring the club ones) fed by `getArticles({ zone: id, status: 'PUBLISHED', ordering: '-published_at' })` and `getAlbums({ zone: id })`.
- [ ] **Step 3: Verify** `npx vite build` → Expected: exit 0.
- [ ] **Step 4: Commit.**

---

### Task 12: Full regression + deploy

- [ ] **Step 1:** Run `manage.py test zones teams importer news media_app` → Expected: all pass.
- [ ] **Step 2:** `cd modernist && npx vite build` → Expected: exit 0.
- [ ] **Step 3:** Commit any remaining changes; push `modernist`; confirm Railway migrate/deploy; `firebase deploy --only hosting --project aqua-athletic-41fad`.
- [ ] **Step 4:** Admin-preview the zone page in prod: open a zone with member clubs, click through each new tab, confirm data renders and empty tabs hide. Report.
